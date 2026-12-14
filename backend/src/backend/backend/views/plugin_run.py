import re
import json
import uuid
import logging
import shutil
import time

from django.http import JsonResponse
from rest_framework import serializers


from backend.models import Video, PluginRun
from backend.permissions import readable, unreadable_references, writable
from backend.plugin_catalogue import is_available
from backend.plugin_manager import PluginManager
from backend.plugin_uploads import new_upload_dir
from backend.utils import download_file
from backend.plugin_run_actions import RestartRefused, delete_plugin_runs, restart_plugin_run

from backend.serializers import PluginRunRequestSerializer
from backend.utils.api import ApiView, error_response, query_flag

logger = logging.getLogger(__name__)


class PluginRunNew(ApiView):
    json_body = False  # multipart/form data


    def post(self, request):
        try:

            if request.content_type == "application/json" or (
                request.content_type.startswith("application/json")):
                body = json.loads(request.body or b"{}")
                payload = {
                    "plugin": body.get("plugin"),
                    "video_id": body.get("video_id"),
                    "parameters": body.get("parameters"),
                }
            else:
                raw_parameters = request.POST.get("parameters")
                payload = {
                    "plugin": request.POST.get("plugin"),
                    "video_id": request.POST.get("video_id"),
                    "parameters": json.loads(raw_parameters) if raw_parameters else None,
                }

            serializer = PluginRunRequestSerializer(data=payload)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data

            # The video must be writable, and every object the parameters refer to readable.
            video_db = writable(Video, request.user).filter(id=data["video_id"]).first()
            if video_db is None:
                raise serializers.ValidationError({"video_id": ["Unknown video"]})
            denied = unreadable_references(data["parameters"], request.user)
            if denied:
                raise serializers.ValidationError({name: ["Unknown object"] for name in denied})
            # don't create a run whose Ray plugins are not deployed; it could only fail
            if not is_available(data["plugin"]):
                return JsonResponse({"status": "error", "type": "plugin_unavailable"}, status=400)

            output_dir = new_upload_dir()
            file_parameters = {}

            for key, uploaded_file in request.FILES.items():
                m = re.match(r"^file_(.*?)$", key)
                if not m:
                    continue

                data_id_uuid = uuid.uuid4().hex
                download_result = download_file(
                    output_dir=output_dir,
                    output_name=data_id_uuid,
                    file=uploaded_file,
                    max_size=request.user.max_file_size,
                )

                if download_result.get("status") != "ok":
                    # e.g. file_too_large (over the user's max_file_size): don't start the
                    # run without the file the user meant to pass
                    shutil.rmtree(output_dir, ignore_errors=True)  # with the files stored before this one
                    return JsonResponse(download_result, status=413 if download_result.get("type") == "file_too_large" else 400)
                file_parameters[m.group(1)] = {
                    "value": download_result["origin"],
                    "path": str(download_result["path"]),  # the task payload is JSON
                }

            if not file_parameters:
                shutil.rmtree(output_dir, ignore_errors=True)  # nothing was uploaded

            parameters = data["parameters"].copy()
            parameters["_files"] = file_parameters

            plugin_manager = PluginManager()

            result = None
            try:
                result = plugin_manager(
                    data["plugin"],
                    user=request.user,
                    video=video_db,
                    run_async=True,
                    parameters=parameters,
                )
            finally:
                if not result:
                    # no task will read the files (invalid parameters, enqueue failed)
                    shutil.rmtree(output_dir, ignore_errors=True)

            if not result:
                return JsonResponse(
                    {"status": "error", "type": "plugin_not_started"},
                    status=500,
                )

            return JsonResponse(
                {
                    "status": "ok",
                    "plugin_run_id": result.get("plugin_run_id"),
                    "entry": result.get("entry"),
                }
            )

        except serializers.ValidationError as e:
            return JsonResponse(
                {"status": "error", "type": "validation_error", "errors": e.detail},
                status=400,
            )
        except json.JSONDecodeError:
            return JsonResponse(
                {"status": "error", "type": "wrong_request_body"},
                status=400,
            )
        except Exception:
            logger.exception("Failed to create new plugin run")
            return JsonResponse({"status": "error"}, status=500)


class PluginRunDelete(ApiView):
    def post(self, request):
        try:

            data = request.data

            if "plugin_list" not in data:
                return JsonResponse(
                    {"status": "error", "type": "missing_values_plugin_list"}
                )

            plugin_list = data.get("plugin_list")

            if list(plugin_list)[0] == 'all':
                # "all" means the caller's own runs, for admins too
                runs = PluginRun.objects.filter(video__owner=request.user)
            else:
                # admins may delete any user's runs by id
                runs = writable(PluginRun, request.user).filter(id__in=plugin_list)
            
            deleted = delete_plugin_runs(runs, reason="user_delete")

            return JsonResponse({"status": "ok", "deleted_items": deleted})
        except Exception:
            logger.exception("Failed to delete PluginRun")
            return JsonResponse({"status": "error"})


class PluginRunRestart(ApiView):
    """Stop a run and start its plugin again with adjusted parameters (docs/components/backend/plugin-runs.md, Restart).

    Body: {"plugin_run_id", "parameters"?, "replace_finished"?}; without "parameters" the run's submitted ones are
    reused; a DONE run is only replaced with "replace_finished": true.
    Answers like plugin/run/new, plus "replaced_plugin_run_id".
    """

    def post(self, request):
        parameters = request.data.get("parameters")
        if parameters is not None and not isinstance(parameters, dict):
            return error_response("validation_error", errors={"parameters": ["parameters must be an object"]})

        run = writable(PluginRun, request.user).filter(id=_uuid_or_none(request.data.get("plugin_run_id"))).first()
        if run is None:
            return error_response("not_exist")

        try:
            result = restart_plugin_run(
                run, request.user, parameters, replace_finished=request.data.get("replace_finished") is True
            )
        except RestartRefused as refused:
            return error_response(refused.type, **refused.fields)
        except serializers.ValidationError as e:
            return error_response("validation_error", errors=e.detail)

        return JsonResponse({
            "status": "ok",
            "plugin_run_id": result["plugin_run_id"],
            "entry": result.get("entry"),
            "replaced_plugin_run_id": run.id.hex,
        })


def _uuid_or_none(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


class PluginRunList(ApiView):
    def get(self, request):
        start = time.time()

        plugin_manager = PluginManager()
        try:
            video_id = request.GET.get("video_id")
            if video_id:
                analyses = readable(PluginRun, request.user).filter(video__id=video_id)
            else:
                analyses = PluginRun.objects.filter(video__owner=request.user)
            add_results = query_flag(request, "add_results")

            analyses = analyses.prefetch_related("video")

            end = time.time()
            logger.debug(f"Listing plugin before entry creation took {end - start}s")
            if add_results:
                entries = []
                for x in analyses:
                    results = plugin_manager.get_results(x)
                    if results:
                        entries.append({**x.to_dict(), "results": results})
                    else:
                        entries.append({**x.to_dict()})
            else:
                entries = [x.to_dict() for x in analyses]

            end = time.time()
            logger.debug(f"Listing plugin runs took {end - start}s")
            return JsonResponse({"status": "ok", "entries": entries})
        except Exception:
            logger.exception('Failed to list plugin runs')
            return JsonResponse({"status": "error"})
