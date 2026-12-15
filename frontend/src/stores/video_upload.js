import axios, { errorBody } from "../plugins/axios";
import config from "../../app.config";
import { useVideoStore } from "@/stores/video";
import { useErrorStore } from "@/stores/error";
import { defineStore } from "pinia";
import { useUploadTracker } from "@/composables/useUploadTracker";

export const useVideoUploadStore = defineStore("videoUpload", () => {
  const { isUploading, progress, etaSeconds: uploadEtaSeconds, start, finish, onUploadProgress } =
    useUploadTracker();

  const upload = async (params) => {
    const videoStore = useVideoStore();
    const formData = new FormData();
    formData.append("file", params.video.file);
    formData.append("title", params.video.title);
    formData.append("fieldLength", params.video.fieldLength);
    formData.append("fieldWidth", params.video.fieldWidth);
    // optional metadata: "none" (= not specified) or empty is left out, so the backend stores null
    ["division", "currentPosition", "totalNumberofTeams", "ageGroup"].forEach((key) => {
      const value = params.video[key];
      if (value !== null && value !== undefined && value !== "" && value !== "none") {
        formData.append(key, value);
      }
    });
    formData.append("sport", params.video.sport);

    start();

    try {
      const res = await axios.post(`${config.API_LOCATION}/video/upload`, formData, {
        headers: { "Content-Type": "multipart/form-data" },
        onUploadProgress,
      });

      res.data.entries.forEach((entry) => {
        videoStore.addToStore(entry);
      });
    } catch (error) {
      const errorStore = useErrorStore();
      errorStore.setError("video_upload", errorBody(error).type);
    } finally {
      finish();
    }
  };

  return {
    isUploading,
    progress,
    uploadEtaSeconds,
    upload,
  };
});
