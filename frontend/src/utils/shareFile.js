export async function shareImageFile(file, { title = "灵山打卡", text = "分享一张打卡照片。" } = {}) {
  if (!file) return { ok: false, method: "unavailable", reason: "missing_file" };
  if (typeof navigator !== "undefined" && typeof navigator.share === "function") {
    try {
      if (typeof navigator.canShare === "function" && navigator.canShare({ files: [file] })) {
        await navigator.share({ title, text, files: [file] });
        return { ok: true, method: "file-share" };
      }
    } catch (error) {
      if (error?.name === "AbortError") return { ok: false, method: "cancelled" };
      return { ok: false, method: "share-error", error };
    }
  }
  return downloadFile(file);
}

export function downloadFile(file, filename = file?.name || "灵山打卡.jpg") {
  if (!file || typeof document === "undefined") {
    return { ok: false, method: "unavailable", reason: "download_unavailable" };
  }
  const url = URL.createObjectURL(file);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  anchor.click();
  queueMicrotask(() => URL.revokeObjectURL(url));
  return { ok: true, method: "download" };
}
