export const PORTAL_LANDMARK_META = Object.freeze({
  guide: {
    id: "guide",
    isPrimary: true,
    defaultTitle: "AI 数字人导游",
    landmarkName: "灵山大佛",
    landmarkSub: "88米青铜圣像",
    description: "唤醒智能数字人导游，语音对话讲解灵山历史、建筑与实时游览服务。",
    actionLabel: "进入数字人导览",
    icon: "landmark",
    accent: "#c49b4c",
    to: { path: "/tourist" },
  },
  explore: {
    id: "explore",
    isPrimary: false,
    defaultTitle: "景点探索",
    landmarkName: "灵山梵宫",
    landmarkSub: "五座金顶殿堂",
    description: "一览灵山二十二处核心景致，深入建筑艺术、拍照识景与专题解读。",
    actionLabel: "开启景点探索",
    icon: "courtyard",
    accent: "#b98a3c",
    to: { path: "/tourist", query: { tool: "explore" } },
  },
  map: {
    id: "map",
    isPrimary: false,
    defaultTitle: "实时地图",
    landmarkName: "祥符览胜台",
    landmarkSub: "全园空间导览",
    description: "切换精确景区地图，查看实时定位、区域分布、周边服务与语音伴游。",
    actionLabel: "查看实时地图",
    icon: "location",
    accent: "#2d6b63",
    to: { path: "/tourist", query: { tool: "map" } },
  },
  route: {
    id: "route",
    isPrimary: false,
    defaultTitle: "智能路线",
    landmarkName: "九龙灌浴",
    landmarkSub: "中轴游览金脉",
    description: "按时长、天气与兴趣智能规划游览路线，串联精华地标不走回头路。",
    actionLabel: "规划智能路线",
    icon: "itinerary",
    accent: "#a8563c",
    to: { path: "/tourist", query: { tool: "route" } },
  },
  quiz: {
    id: "quiz",
    isPrimary: false,
    defaultTitle: "文化故事",
    landmarkName: "五印坛城",
    landmarkSub: "湖心藏式圣殿",
    description: "聆听千年古刹典故、建筑礼制与趣味问答，读懂灵山胜境的文化脉络。",
    actionLabel: "探索文化故事",
    icon: "scroll",
    accent: "#8e352f",
    to: { path: "/tourist", query: { tool: "quiz" } },
  },
  offline: {
    id: "offline",
    isPrimary: false,
    isOfflineGame: true,
    defaultTitle: "山径跑酷",
    landmarkName: "鹿鸣山径",
    landmarkSub: "离线伴游 · 纸雕跑酷",
    description: "体验纸雕山水 Q 版「山径跑酷」小游戏，同时支持断网应急地图与景区求助。",
    actionLabel: "畅玩山径跑酷",
    icon: "trail",
    accent: "#b4462f",
    externalHref: "/offline.html",
  },
});

export function resolvePortalEntries(touristSettings) {
  const settings = touristSettings || {};
  const configuredModules = Array.isArray(settings.modules) ? settings.modules : [];
  const configuredMap = new Map(configuredModules.map((m) => [m.id, m]));

  const primaryGuideTitle = settings.guide_name
    ? `AI 数字人导游 · ${settings.guide_name}`
    : PORTAL_LANDMARK_META.guide.defaultTitle;

  const primaryEntry = {
    ...PORTAL_LANDMARK_META.guide,
    title: PORTAL_LANDMARK_META.guide.defaultTitle,
    ctaTitle: primaryGuideTitle,
    enabled: true,
    order: 0,
  };

  const moduleIds = ["explore", "map", "route", "quiz"];
  const configuredToolEntries = moduleIds
    .map((id, fallbackIndex) => {
      const meta = PORTAL_LANDMARK_META[id];
      const remote = configuredMap.get(id);
      return {
        ...meta,
        title: remote?.title?.trim() || meta.defaultTitle,
        enabled: remote ? remote.enabled !== false : true,
        order: typeof remote?.order === "number" ? remote.order : (fallbackIndex + 1) * 10,
        fallbackIndex,
      };
    })
    .filter((item) => item.enabled)
    .sort((a, b) => a.order - b.order || a.fallbackIndex - b.fallbackIndex);

  // Offline mini-game & companion entry is always available locally alongside online modules
  const offlineEntry = {
    ...PORTAL_LANDMARK_META.offline,
    title: PORTAL_LANDMARK_META.offline.defaultTitle,
    enabled: true,
    order: 999,
    fallbackIndex: 99,
  };

  const toolEntries = [...configuredToolEntries, offlineEntry];

  return {
    primaryEntry,
    toolEntries,
    allEntries: [primaryEntry, ...toolEntries],
  };
}
