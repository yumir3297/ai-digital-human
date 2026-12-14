const DEFAULT_SLOGAN = "灵山胜境 · 一步一景，一念一境";
const CARD_WIDTH = 1080;
const CARD_HEIGHT = 1350;
const PHOTO_HEIGHT = 1030;

export const CHECKIN_CARD_SIZE = Object.freeze({ width: CARD_WIDTH, height: CARD_HEIGHT });

/**
 * Create a local-only share card. The spot label is supplied by the visitor;
 * it is deliberately not inferred from the image or presented as a visit proof.
 */
export async function createCheckinCard(source, {
  spotName = "灵山胜境",
  note = "",
  brandName = "灵山数字人导游",
  guideName = "",
  slogan = DEFAULT_SLOGAN,
  createdAt = new Date(),
  filename = "灵山打卡.jpg",
} = {}) {
  if (!source) throw new Error("缺少照片。");
  if (typeof document === "undefined" || typeof Image === "undefined") {
    throw new Error("当前环境无法生成打卡海报。");
  }

  const image = await loadImage(source);
  const canvas = document.createElement("canvas");
  canvas.width = CARD_WIDTH;
  canvas.height = CARD_HEIGHT;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("当前浏览器无法生成打卡海报。");

  context.fillStyle = "#10251d";
  context.fillRect(0, 0, CARD_WIDTH, CARD_HEIGHT);
  drawCover(context, image, 0, 0, CARD_WIDTH, PHOTO_HEIGHT);

  const gradient = context.createLinearGradient(0, PHOTO_HEIGHT - 260, 0, PHOTO_HEIGHT + 40);
  gradient.addColorStop(0, "rgba(16,37,29,0)");
  gradient.addColorStop(1, "rgba(16,37,29,0.94)");
  context.fillStyle = gradient;
  context.fillRect(0, PHOTO_HEIGHT - 300, CARD_WIDTH, 340);

  context.fillStyle = "#f5e8bd";
  context.font = "600 52px sans-serif";
  context.fillText(`自选标签：${safeText(spotName, 18)}`, 64, 890);
  context.fillStyle = "#ffffff";
  context.font = "32px sans-serif";
  context.fillText(formatDate(createdAt), 66, 944);

  context.fillStyle = "#f7f4e9";
  context.font = "600 34px sans-serif";
  context.fillText(safeText(brandName, 26), 64, 1120);
  if (guideName) {
    context.fillStyle = "#b8d4bd";
    context.font = "28px sans-serif";
    context.fillText(`导游：${safeText(guideName, 18)}`, 64, 1168);
  }
  context.fillStyle = "#d9c88f";
  context.font = "28px sans-serif";
  context.fillText(safeText(slogan, 28), 64, 1248);
  if (note.trim()) {
    context.fillStyle = "#d8e6da";
    context.font = "26px sans-serif";
    context.fillText(safeText(note, 30), 64, 1298);
  }

  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
  if (!blob) throw new Error("打卡海报生成失败，请重试。");
  return typeof File === "function"
    ? new File([blob], filename, { type: "image/jpeg" })
    : blob;
}

function loadImage(source) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    let objectUrl = "";
    image.onload = () => {
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      resolve(image);
    };
    image.onerror = () => {
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      reject(new Error("照片读取失败，请重新选择。"));
    };
    if (typeof source === "string") {
      image.src = source;
    } else {
      objectUrl = URL.createObjectURL(source);
      image.src = objectUrl;
    }
  });
}

function drawCover(context, image, x, y, width, height) {
  const sourceRatio = image.width / image.height;
  const targetRatio = width / height;
  let sourceWidth = image.width;
  let sourceHeight = image.height;
  let sourceX = 0;
  let sourceY = 0;
  if (sourceRatio > targetRatio) {
    sourceWidth = image.height * targetRatio;
    sourceX = (image.width - sourceWidth) / 2;
  } else {
    sourceHeight = image.width / targetRatio;
    sourceY = (image.height - sourceHeight) / 2;
  }
  context.drawImage(image, sourceX, sourceY, sourceWidth, sourceHeight, x, y, width, height);
}

function safeText(value, maxLength) {
  return String(value || "").replace(/[\r\n]+/g, " ").trim().slice(0, maxLength);
}

function formatDate(value) {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "灵山 · 今日留影";
  return new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium" }).format(date);
}
