<template>
  <div class="guide-tool-content map-tool map-workspace">
    <div class="map-stage">
      <div ref="mapEl" class="map-canvas" aria-label="景区示意地图"></div>
      <div v-if="!licensedBuild" class="map-layer-switch" role="group" aria-label="底图切换">
        <button type="button" :class="{ active: layer === 'vec' }" @click="setLayer('vec')">矢量</button>
        <button type="button" :class="{ active: layer === 'img' }" @click="setLayer('img')">影像</button>
      </div>
      <button type="button" class="map-color-toggle" :class="{ active: showColor }" :aria-pressed="showColor" @click="showColor = !showColor">
        <i :style="{ background: colorHex }"></i>景区颜色
      </button>
      <button type="button" class="map-narrate-toggle" :class="{ active: narrateOn }" :aria-pressed="narrateOn" @click="toggleNarrate">
        {{ narrateOn ? "关闭讲解设置" : "开启讲解设置" }}
      </button>
      <div class="map-geo-tip" v-if="narrateOn && geo.error">{{ geo.error }}</div>
      <div v-if="selectedSpot" class="map-place-card">
        <div><strong>{{ selectedSpot.name }}</strong><p>{{ selectedSpot.desc }}</p></div>
        <button type="button" :disabled="busy" @click="askGuide">讲解</button>
      </div>
      <SpotNarrationCard
        v-if="narration.activeSpot.value"
        :spot="narration.activeSpot.value"
        :text="narrationText"
        :progress="narrationProgress"
        :loading="narrationLoading"
        :playing="narrationIsPlaying"
        :degraded="narrationDegraded"
        @replay="playNarration(narration.activeSpot.value)"
        @stop="stopNarration"
        @close="closeNarration"
      />
      <div class="map-legend" aria-hidden="true">
        <span v-for="zone in zoneList" :key="zone.key"><i :style="{ background: zone.color }"></i>{{ zone.label }}</span>
      </div>
    </div>

    <details class="map-info-panel">
      <summary><span>路线、景点与客流</span><span class="map-drawer-state" aria-hidden="true"><em class="state-closed">展开 ⌃</em><em class="state-open">收起 ⌄</em></span></summary>
      <div class="map-info-content">
    <p class="tool-description">地图 × 数字人导览：查看天气与演示客流，选一条路线，让导游陪你出发。</p>
    <div class="map-narrate-bar" v-if="narrateOn">
      <button type="button" @click="toggleWalk">{{ walking ? "停止巡游" : "模拟巡游" }}</button>
      <span>模式：{{ modeLabel }}</span>
    </div>
    <p v-if="narrateOn" class="map-note">自动讲解使用演示景点坐标，仅在模拟定位时触发；真实定位下可选择景点，再点击“让导游讲讲”。</p>

    <div class="map-live">
      <div v-if="hasWeather" class="map-live-item" :class="{ 'map-live-item--span': liveItemCount === 3 }">
        <span class="k">天气信息</span>
        <span class="v">{{ weather ? `${weather.icon} ${weather.temp}°C ${weather.description}` : '正在获取…' }}</span>
      </div>
      <div v-if="hasScenicColor" class="map-live-item" :class="{ 'map-live-item--span': liveItemCount === 3 && !hasWeather }">
        <span class="k">景区颜色提示</span>
        <span class="v"><i class="live-dot" :style="{ background: colorHex }"></i>{{ colorText }}</span>
      </div>
      <div class="map-live-item">
        <span class="k">在园人数 · 演示</span>
        <span class="v">{{ crowd.total.toLocaleString() }} 人</span>
      </div>
      <div class="map-live-item">
        <span class="k">舒适度</span>
        <span class="v" :class="{ warn: crowd.comfort === '较拥挤' }">{{ crowd.comfort }}</span>
      </div>
    </div>
    <p v-if="!hasWeather && !hasScenicColor" class="map-weather-fallback">天气与色彩提示暂未接入 · 以下客流为演示数据</p>

    <div class="map-bars">
      <div v-for="zone in crowd.zones" :key="zone.key" class="map-bar">
        <div class="map-bar-top">
          <span class="map-bar-label"><i class="zone-swatch" :style="{ background: zoneColor(zone.key) }"></i>{{ zone.label }}</span>
          <b>{{ zone.occ.toLocaleString() }} 人 · {{ zone.pct }}%</b>
        </div>
        <div class="map-bar-track"><div class="map-bar-fill" :class="{ warn: zone.pct >= 80 }" :style="{ width: zone.pct + '%', background: zone.pct >= 80 ? undefined : zoneColor(zone.key) }"></div></div>
      </div>
    </div>

    <h4 class="map-subtitle">路线规划</h4>
    <select v-model="routeId" class="map-select" aria-label="选择游览路线">
      <option v-for="item in routes" :key="item.id" :value="item.id">{{ item.title }} · {{ item.duration_label }}</option>
    </select>
    <div v-if="activeRoute" class="map-route-steps">
      <template v-for="(spot, index) in activeRoute.spots" :key="index">
        <span class="step">{{ cleanName(spot) }}</span>
        <span v-if="index < activeRoute.spots.length - 1" class="arrow">→</span>
      </template>
    </div>

    <h4 class="map-subtitle">已确认行程</h4>
    <div v-if="confirmedStops.length" class="confirmed-itinerary">
      <div v-for="(stop, index) in confirmedStops" :key="stop.stop_id" class="confirmed-itinerary-row">
        <button type="button" :disabled="!stop.coordinate_evidence_id" @click="focusConfirmedStop(stop)">
          <strong>{{ index + 1 }}. {{ stop.name }}</strong><small>{{ stop.coordinate_evidence_id ? '已发布坐标依据' : '暂无可验证坐标' }} · {{ progressLabel(stop.stop_id) }}</small>
        </button>
        <button v-if="progressLabel(stop.stop_id) === '当前'" type="button" :disabled="busy || !stop.qa_attraction_id" @click="emit('ask', { query: `请介绍${stop.name}`, attractionId: stop.qa_attraction_id })">介绍当前点</button>
      </div>
    </div>
    <p v-else class="map-note">打开已保存的 V2 游览后，这里会显示带坐标依据的停留点。</p>

    <h4 class="map-subtitle">分区景点</h4>
    <div class="tool-chips" aria-label="按分区筛选">
      <button v-for="zone in zoneFilters" :key="zone.key" type="button" :class="{ active: zoneFilter === zone.key }" :aria-pressed="zoneFilter === zone.key" @click="zoneFilter = zone.key">{{ zone.label }}</button>
    </div>
    <div class="map-poi-list">
      <button v-for="spot in filteredSpots" :key="spot.name" type="button" class="map-poi" :class="{ active: spot.name === selectedName }" @click="focusSpot(spot.name)">
        <span class="poi-badge" :style="{ background: zoneColor(spot.zone) }" aria-hidden="true" v-html="spotPinSvg(spot.type)"></span>
        <span class="info"><strong>{{ spot.name }}</strong><small>{{ spot.desc }}</small></span>
      </button>
    </div>

    <button type="button" class="tool-primary" :disabled="busy" @click="askGuide">{{ askLabel }} <GuideIcon name="mic" /></button>
    <p class="map-note">客流为演示数据，景点坐标包含演示值；天气信息可能不可用或有延迟，请以当地官方信息为准。</p>
      </div>
      <div class="map-drawer-fade" aria-hidden="true"></div>
    </details>
  </div>
</template>

<script setup>
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from "vue";
import { storeToRefs } from "pinia";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import GuideIcon from "../../components/GuideIcon.vue";
import SpotNarrationCard from "../../components/SpotNarrationCard.vue";
import { scenicSpots, PRESET_ROUTES } from "../../constants/touristCatalog";
import { LINGSHAN_CENTER, MAP_ZONES, SPOT_COORDS, ROUTE_ALIASES } from "../../constants/mapSpots";
import { useAudioPlayer } from "../../composables/useAudioPlayer";
import { useGeolocation, demoNarrationPosition, canFinishNarration } from "../../composables/useGeolocation";
import { useNarration } from "../../composables/useNarration";
import { speechText } from "../../constants/narration";
import { fetchSpotNarration } from "../../api/narration";
import { fetchItineraryCatalog } from "../../api/itinerary";
import { useTourSessionsStore } from "../../stores/tourSessions";
import { useGuideLocationStore } from "../../stores/guideLocation";
import { useGuidePlaybackStore } from "../../stores/guidePlayback";
import { useInteractionStore } from "../../stores/interaction";
import { createLatestRequest } from "../../utils/latestRequest";

const props = defineProps({
  busy: { type: Boolean, default: false },
  weather: { type: Object, default: null },
  weatherLoading: { type: Boolean, default: false },
  scenicColor: { type: Object, default: null },
  colorLabel: { type: String, default: "" },
  speechRate: { type: Number, default: 1 },
});
const emit = defineEmits(["ask"]);
const tourStore = useTourSessionsStore();
const guideLocation = useGuideLocationStore();
const guidePlayback = useGuidePlaybackStore();
const { completedDemoSpots } = storeToRefs(guidePlayback);
const interactionStore = useInteractionStore();
const itineraryCatalog = ref({ items: [] });
const confirmedStops = computed(() => {
  const snapshot = tourStore.current?.snapshot;
  if (snapshot?.schema_version !== 2) return [];
  const entries = new Map((itineraryCatalog.value.items || []).map(entry => [entry.spot_code, entry]));
  return (snapshot.stops || []).filter(stop => stop.kind === "visit").map(stop => {
    const entry = entries.get(stop.spot_code);
    const current = entry && entry.entry_id === stop.source_entry_id && entry.published_revision_id === stop.source_revision_id;
    const qaAttraction = current ? interactionStore.bootstrap.attractions.find(item => item.attraction_code === stop.spot_code) : null;
    return { ...stop, latitude: current ? entry.latitude : null, longitude: current ? entry.longitude : null,
      coordinate_evidence_id: current ? entry.coordinate_evidence_id : null, qa_attraction_id: qaAttraction?.id || null };
  });
});

const colorHex = computed(() => props.scenicColor?.hex || "#2D5A4B");
const colorText = computed(() => props.colorLabel || props.scenicColor?.label || "暂无数据");
const hasWeather = computed(() => Boolean(props.weather || props.weatherLoading));
const hasScenicColor = computed(() => Boolean(colorText.value && colorText.value !== "暂无数据"));
const liveItemCount = computed(() => 2 + (hasWeather.value ? 1 : 0) + (hasScenicColor.value ? 1 : 0));

const spots = scenicSpots
  .filter((spot) => SPOT_COORDS[spot.name])
  .map((spot) => ({ ...spot, ...SPOT_COORDS[spot.name] }));
const spotByName = Object.fromEntries(spots.map((spot) => [spot.name, spot]));

const zoneList = Object.entries(MAP_ZONES).map(([key, zone]) => ({ key, ...zone }));
const zoneFilters = [{ key: "all", label: "全部" }, ...zoneList];

function zoneColor(zoneKey) {
  return MAP_ZONES[zoneKey]?.color || "#2d5a4b";
}

function spotPinSvg(type) {
  const icons = {
    foxiang: `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="4.2" r="1.8"/><path d="M4.5 13.5h7M5.5 11.2c.5-2 1.3-3.2 2.5-3.2s2 1.2 2.5 3.2M3.5 13.5c1-1.2 2.5-2 4.5-2s3.5.8 4.5 2"/></svg>`,
    simiao: `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 7 8 3l5.5 4M4 7v6.5M12 7v6.5M6.5 13.5V9.5h3v4M2.5 13.5h11"/></svg>`,
    ziran: `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2 11.5 6 5.5l2.8 4 1.8-2.4L14 11.5M2 13.5c2-.8 4 .8 6 0s4 .8 6 0"/></svg>`,
    wenhua: `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 3.5h9v9h-9zM6 6.5h4M6 9.5h4"/></svg>`,
  };
  return icons[type] || icons.wenhua;
}

function resolveSpot(text) {
  const bare = String(text || "").replace(/[（(].*?[）)]/g, "").trim();
  if (!bare) return null;
  if (spotByName[bare]) return spotByName[bare];
  const contained = spots.find((spot) => bare.includes(spot.name));
  if (contained) return contained;
  return ROUTE_ALIASES[bare] ? spotByName[ROUTE_ALIASES[bare]] || null : null;
}

/* ---------- 地图 ---------- */
const mapEl = ref(null);
const layer = ref("vec");
const showColor = ref(false);
const licensedBuild = import.meta.env.VITE_PUBLIC_BUILD_MODE !== "internal";
let map = null;
let vecLayer = null;
let imgLayer = null;
let colorOverlay = null;
let routeLine = null;
let itineraryLayer = null;
let resizeObserver = null;
let meMarker = null;
const markers = {};

// 景区颜色覆盖范围：由景点演示坐标外扩生成（非测绘边界，仅用于风险着色示意）
const scenicBounds = L.latLngBounds(spots.map((spot) => [spot.lat, spot.lng])).pad(0.14);

function renderColorOverlay() {
  if (!map) return;
  if (colorOverlay) { map.removeLayer(colorOverlay); colorOverlay = null; }
  if (!showColor.value) return;
  colorOverlay = L.rectangle(scenicBounds, {
    color: colorHex.value,
    weight: 1.5,
    opacity: 0.7,
    fillColor: colorHex.value,
    fillOpacity: 0.24,
    dashArray: "5 6",
  }).addTo(map);
  colorOverlay.bindTooltip(colorText.value, { className: "map-tip", sticky: true });
}

watch([showColor, colorHex, colorText], renderColorOverlay);

function initMap() {
  map = L.map(mapEl.value, { zoomControl: true, attributionControl: false }).setView(LINGSHAN_CENTER, 15);
  if (!licensedBuild) {
    vecLayer = L.tileLayer("https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}", { subdomains: ["1", "2", "3", "4"], maxZoom: 18 });
    imgLayer = L.tileLayer("https://webst0{s}.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}", { subdomains: ["1", "2", "3", "4"], maxZoom: 18 });
    vecLayer.addTo(map);
  } else {
    L.rectangle(scenicBounds, { color: "#527b60", weight: 1, fillColor: "#dce7d7", fillOpacity: 0.8 }).addTo(map);
  }
  const attribution = L.control.attribution({ prefix: false });
  if (!licensedBuild) attribution.addAttribution("底图 © 高德地图（测试用途）");
  attribution.addAttribution("天气数据 © 和风天气").addTo(map);

  spots.forEach((spot) => {
    const icon = L.divIcon({
      className: "",
      html: `<div class="map-pin zone-${spot.zone}"><span>${spotPinSvg(spot.type)}</span></div>`,
      iconSize: [24, 24],
      iconAnchor: [12, 22],
    });
    const marker = L.marker([spot.lat, spot.lng], { icon, riseOnHover: true }).addTo(map);
    marker.bindTooltip(spot.name, { className: "map-tip", direction: "top", offset: [0, -18] });
    marker.on("click", () => { selectedName.value = spot.name; });
    markers[spot.name] = marker;
  });
  itineraryLayer = L.layerGroup().addTo(map);
  renderConfirmedItinerary();

  resizeObserver = new ResizeObserver(() => map.invalidateSize());
  resizeObserver.observe(mapEl.value);
  setTimeout(() => map.invalidateSize(), 350);
  renderColorOverlay();

  watch(() => geo.position.value, (pos) => {
    if (!map) return;
    if (!pos) {
      if (meMarker) { map.removeLayer(meMarker); meMarker = null; }
      return;
    }
    const latlng = [pos.lat, pos.lng];
    if (!meMarker) {
      meMarker = L.circleMarker(latlng, { radius: 7, color: "#fff", weight: 2, fillColor: "#2f7d7d", fillOpacity: 0.95 }).addTo(map);
    } else {
      meMarker.setLatLng(latlng);
    }
  });
}

function renderConfirmedItinerary() {
  if (!map || !itineraryLayer) return;
  itineraryLayer.clearLayers();
  confirmedStops.value.forEach((stop, index) => {
    if (!stop.coordinate_evidence_id || !Number.isFinite(stop.latitude) || !Number.isFinite(stop.longitude)) return;
    const tooltip = document.createElement("span");
    tooltip.textContent = `${index + 1}. ${stop.name}`;
    L.marker([stop.latitude, stop.longitude], { icon: L.divIcon({ className: "", html: `<div class="itinerary-pin">${index + 1}</div>`, iconSize: [26, 26], iconAnchor: [13, 13] }), zIndexOffset: 900 })
      .bindTooltip(tooltip, { className: "map-tip" }).addTo(itineraryLayer);
  });
}
function progressLabel(id) { return ({ current: "当前", completed: "已完成", skipped: "已跳过", pending: "待游览" }[tourStore.progress?.status_by_stop?.[id]] || "待游览"); }
function focusConfirmedStop(stop) { if (map && stop.coordinate_evidence_id) map.flyTo([stop.latitude, stop.longitude], Math.max(map.getZoom(), 16), { duration: 0.6 }); }
watch(confirmedStops, renderConfirmedItinerary, { deep: true });

function setLayer(next) {
  if (licensedBuild) return;
  layer.value = next;
  if (!map) return;
  if (next === "img") { map.removeLayer(vecLayer); imgLayer.addTo(map); }
  else { map.removeLayer(imgLayer); vecLayer.addTo(map); }
}

function focusSpot(name) {
  const spot = spotByName[name];
  if (!spot || !map) return;
  selectedName.value = name;
  map.flyTo([spot.lat, spot.lng], Math.max(map.getZoom(), 16), { duration: 0.6 });
  markers[name]?.openTooltip();
}

/* ---------- 客流（热度模型演示） ---------- */
function hourFactor() {
  const hour = new Date().getHours();
  if (hour < 8) return 0.12;
  if (hour < 10) return 0.5;
  if (hour < 12) return 0.82;
  if (hour < 14) return 1.0;
  if (hour < 16) return 0.86;
  if (hour < 18) return 0.5;
  return 0.16;
}

const crowd = computed(() => {
  const factor = hourFactor();
  const zones = zoneList.map((zone) => {
    const occ = Math.round(spots.filter((spot) => spot.zone === zone.key).reduce((sum, spot) => sum + spot.heat * 5.2 * factor, 0));
    return { key: zone.key, label: zone.label, occ, pct: Math.min(100, Math.round((occ / zone.capacity) * 100)) };
  });
  const total = zones.reduce((sum, zone) => sum + zone.occ, 0);
  const maxRatio = Math.max(...zones.map((zone) => zone.occ / (MAP_ZONES[zone.key]?.capacity || 1)));
  const comfort = maxRatio > 0.82 ? "较拥挤" : maxRatio > 0.6 ? "舒适" : "宽松";
  return { zones, total, comfort };
});

/* ---------- 路线 ---------- */
const routes = PRESET_ROUTES;
const routeId = ref(routes[0].id);
const activeRoute = computed(() => routes.find((item) => item.id === routeId.value) || null);

function cleanName(text) {
  return String(text).replace(/[（(].*?[）)]/g, "");
}

watch([routeId, () => map], () => {
  if (!map || !activeRoute.value) return;
  const points = activeRoute.value.spots.map(resolveSpot).filter(Boolean).map((spot) => [spot.lat, spot.lng]);
  if (routeLine) { map.removeLayer(routeLine); routeLine = null; }
  if (points.length > 1) {
    routeLine = L.polyline(points, { color: "#c49b4c", weight: 4, opacity: 0.9, dashArray: "2 8", lineCap: "round" }).addTo(map);
    map.fitBounds(routeLine.getBounds(), { padding: [40, 40], maxZoom: 16 });
  }
});

/* ---------- 分区景点 ---------- */
const zoneFilter = ref("all");
const selectedName = ref("");
const selectedSpot = computed(() => spotByName[selectedName.value] || null);
const filteredSpots = computed(() =>
  spots
    .filter((spot) => zoneFilter.value === "all" || spot.zone === zoneFilter.value)
    .slice()
    .sort((a, b) => b.heat - a.heat),
);

/* ---------- 自动讲解（讲解机） ---------- */
const audio = useAudioPlayer();
const geo = useGeolocation();
watch(() => [geo.position.value, geo.mode.value], ([position, mode]) => {
  guideLocation.update(position, mode);
}, { immediate: true });
const narrateOn = ref(false);
const narrationText = ref("");
const narrationProgress = ref(0);
const narrationLoading = ref(false);
const narrationDegraded = ref(false);
const walking = ref(false);
let narrateTimer = null;
let mapToolActive = false;
let activeNarrationSession = null;

const narration = useNarration({
  getPosition: () => demoNarrationPosition(geo.mode.value, geo.position.value),
  getSpots: () => spots,
  isBusy: () => props.busy || audio.isPlaying.value,
  onTrigger: (spot) => playNarration(spot, { automatic: true }),
  completionState: { completed: completedDemoSpots, record: (name) => guidePlayback.recordCompletedDemoSpot(name) },
  // 排队超时只允许中断自己的地图讲解，不能停止聊天或其他媒体源。
  onInterrupt: () => {
    if (!props.busy && activeNarrationSession && audio.activePlayback.value?.id === activeNarrationSession.id) {
      audio.stop(activeNarrationSession.id, "pending-timeout");
      return true;
    }
    return false;
  },
});

const modeLabel = computed(() => {
  const map = { real: "真实定位", sim: "模拟巡游", denied: "定位无权限", unsupported: "定位不可用", out_of_area: "不在景区范围", low_accuracy: "精度不足", idle: "未定位" };
  return map[geo.mode.value] || geo.mode.value;
});

const narrationRequests = createLatestRequest();
const narrationIsPlaying = computed(() => Boolean(
  activeNarrationSession
  && audio.activePlayback.value?.id === activeNarrationSession.id
  && audio.playbackActive.value,
));

function updateNarrationProgress(request, sessionId, value) {
  if (!request.isCurrent() || activeNarrationSession?.id !== sessionId) return;
  const bounded = Math.min(Math.max(Number(value) || 0, 0), 1);
  narrationProgress.value = Math.max(narrationProgress.value, bounded);
}

function claimNarrationSession() {
  let session;
  session = audio.claimPlayback("map-narration", () => {
    if (activeNarrationSession?.id !== session.id) return;
    activeNarrationSession = null;
    narrationLoading.value = false;
    narrationProgress.value = 0;
    narration.status.value = "idle";
  });
  activeNarrationSession = session;
  return session;
}

watch(() => props.busy, (busy) => {
  if (busy) {
    narrationRequests.cancel();
    narrationLoading.value = false;
    if (activeNarrationSession && audio.activePlayback.value?.id === activeNarrationSession.id) {
      audio.stop(activeNarrationSession.id, "visitor-input");
    }
  }
});

async function playNarration(spot, { automatic = false } = {}) {
  if (!spot || props.busy || !mapToolActive) return;
  const request = narrationRequests.begin();
  const playbackSession = claimNarrationSession();
  narrationLoading.value = true;
  narrationDegraded.value = false;
  narrationText.value = spot.desc || "";
  narrationProgress.value = 0;

  let data = null;
  try {
    data = await fetchSpotNarration(spot.name, undefined, { signal: request.signal });
  } catch {
    data = null;
  }

  if (!request.isCurrent() || activeNarrationSession?.id !== playbackSession.id) return;
  if (automatic && (geo.mode.value !== "sim" || !canFinishNarration(geo.mode.value, geo.position.value, spot))) {
    stopNarration();
    throw new Error("自动讲解位置已失效");
  }
  narrationLoading.value = false;
  if (!audio.isCurrentPlaybackSession(playbackSession.id)) return;
  if (data && data.available) {
    // 卡片展示完整讲解词；浏览器朗读兜底只念开头，避免长时间占用播放通道
    narrationText.value = data.text || spot.desc || "";
    narrationDegraded.value = !data.base64_audio;
    audio.enqueue(
      data.base64_audio,
      data.duration_ms || 60000,
      () => { if (request.isCurrent() && activeNarrationSession?.id === playbackSession.id) finishNarration(playbackSession.id); },
      speechText(data.text),
      (p) => updateNarrationProgress(request, playbackSession.id, p),
      { allowBrowserSpeech: true, sessionId: playbackSession.id, rate: props.speechRate,
        onOutcome: ({ outcome, mode }) => {
          // Browser fallback reads only a shortened excerpt; count only a full
          // audio result that belongs to the still-current automatic request.
          if (automatic && outcome === "completed" && mode === "audio" && request.isCurrent() && activeNarrationSession?.id === playbackSession.id) narration.markCompleted(spot.name);
        } },
    );
  } else {
    narrationDegraded.value = true;
    const fallback = spot.desc || `${spot.name}`;
    narrationText.value = fallback;
    audio.enqueue(
      "",
      Math.max(fallback.length * 180, 1200),
      () => { if (request.isCurrent() && activeNarrationSession?.id === playbackSession.id) finishNarration(playbackSession.id); },
      speechText(fallback),
      (p) => updateNarrationProgress(request, playbackSession.id, p),
      { allowBrowserSpeech: true, sessionId: playbackSession.id, rate: props.speechRate },
    );
  }
}

function finishNarration(sessionId) {
  if (!audio.isCurrentPlaybackSession(sessionId) || activeNarrationSession?.id !== sessionId) return;
  activeNarrationSession = null;
  narrationProgress.value = 1;
  narration.status.value = "idle";
  audio.stop(sessionId, "completed");
  narration.drainPending();
}

function stopNarration() {
  narrationRequests.cancel();
  narrationLoading.value = false;
  const session = activeNarrationSession;
  activeNarrationSession = null;
  if (session) audio.stop(session.id);
  narrationProgress.value = 0;
  narration.status.value = "idle";
}

function closeNarration() {
  stopNarration();
  narration.activeSpot.value = null;
}

async function toggleNarrate() {
  narrateOn.value = !narrateOn.value;
  if (narrateOn.value) {
    // 用户手势内同步解锁 AudioContext，保证后续自动播放不被拦截
    await audio.unlock();
    // KeepAlive deactivation or a second toggle may happen while unlock awaits.
    if (mapToolActive && narrateOn.value) geo.start();
  } else {
    geo.stop();
    closeNarration();
    narration.reset();
    walking.value = false;
  }
}

function toggleWalk() {
  if (walking.value) { geo.stopWalk(); walking.value = false; return; }
  const path = activeRoute.value ? activeRoute.value.spots.map(resolveSpot).filter(Boolean) : spots;
  geo.startWalk(path);
  walking.value = true;
}

/* ---------- 交给数字人导游 ---------- */
const askLabel = computed(() => (selectedName.value ? `让导游讲讲${selectedName.value}` : "让导游带我走这条路线"));

function askGuide() {
  if (selectedName.value) {
    emit("ask", { query: `请介绍${selectedName.value}，并根据已发布资料给出游览建议`, attraction: selectedName.value });
    return;
  }
  const route = activeRoute.value;
  if (!route) return;
  emit("ask", { query: `请介绍${route.title}，沿途经过${route.spots.map(cleanName).join("、")}，并给出游览建议` });
}

function startNarrationTimer() {
  if (narrateTimer !== null) return;
  narrateTimer = setInterval(() => {
    if (!mapToolActive || !narrateOn.value) return;
    narration.update();
    narration.drainPending();
  }, 900);
}

function stopNarrationTimer() {
  if (narrateTimer === null) return;
  clearInterval(narrateTimer);
  narrateTimer = null;
}

function activateMapTool() {
  if (mapToolActive) return;
  mapToolActive = true;
  guideLocation.activate(geo.position.value, geo.mode.value);
  startNarrationTimer();
  nextTick(() => map?.invalidateSize());
}

function deactivateMapTool() {
  if (!mapToolActive && narrateTimer === null) return;
  mapToolActive = false;
  stopNarrationTimer();
  narrationRequests.cancel();
  narrationLoading.value = false;
  const session = activeNarrationSession;
  activeNarrationSession = null;
  if (session) audio.stop(session.id, "map-hidden");
  narrateOn.value = false;
  geo.stopWalk();
  geo.stop();
  guideLocation.deactivate();
  walking.value = false;
  narration.reset();
}

onMounted(() => {
  if (!tourStore.current && tourStore.currentId) tourStore.open(tourStore.currentId);
  fetchItineraryCatalog().then(data => { itineraryCatalog.value = data; }).catch(() => {});
  nextTick(initMap);
  activateMapTool();
});
onActivated(activateMapTool);
onDeactivated(deactivateMapTool);

onBeforeUnmount(() => {
  deactivateMapTool();
  if (resizeObserver) resizeObserver.disconnect();
  if (map) { map.remove(); map = null; }
});
</script>

<style scoped>
/* 4px 基准间距体系 + 新中式宣纸松烟风格（与导览主屏及抽屉严格同源） */
.map-tool.map-workspace {
  --sp-1: 4px;
  --sp-2: 8px;
  --sp-3: 12px;
  --sp-4: 16px;
  --sp-6: 24px;
  --map-paper: #f6f3eb;
  --map-card: #fcfaf4;
  --map-soft: #ece7da;
  --map-ink: #1a2a23;
  --map-muted: #55665d;
  --map-pine: #163329;
  --map-gold: #cfa562;
  --map-line: rgba(26, 42, 35, 0.16);
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  padding: 0 !important;
  color: var(--map-ink);
}

.map-stage {
  position: absolute;
  inset: 0;
  isolation: isolate;
  height: auto;
  border-radius: 0;
  overflow: hidden;
  border: 0;
  margin: 0;
  background: #e7e4dc;
}

.map-canvas {
  position: absolute;
  inset: 0;
}

/* 地图悬浮控签：统一宣纸光学玻璃质感、精确 40px 等高与 8px 间距，严格对齐 16px 画布轨 */
.map-layer-switch {
  position: absolute;
  top: var(--sp-4);
  right: var(--sp-4);
  z-index: 400;
  display: flex;
  height: 40px;
  box-sizing: border-box;
  overflow: hidden;
  border-radius: 4px;
  border: 1px solid rgba(181, 141, 77, 0.52);
  background: rgba(248, 244, 234, 0.94);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  box-shadow: 0 4px 12px rgba(22, 51, 41, 0.14);
}

.map-layer-switch button {
  height: 100%;
  padding: 0 var(--sp-3);
  border: 0;
  background: transparent;
  font-size: 12px;
  color: var(--map-muted);
}

.map-layer-switch button + button {
  border-left: 1px solid rgba(181, 141, 77, 0.34);
}

.map-layer-switch button.active {
  background: var(--map-pine);
  color: #fffdf6;
  font-weight: 500;
}

.map-color-toggle {
  position: absolute;
  top: var(--sp-4);
  left: var(--sp-4);
  z-index: 400;
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  height: 40px;
  box-sizing: border-box;
  padding: 0 var(--sp-3);
  border-radius: 4px;
  border: 1px solid rgba(181, 141, 77, 0.52);
  background: rgba(248, 244, 234, 0.94);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  box-shadow: 0 4px 12px rgba(22, 51, 41, 0.14);
  font-size: 12px;
  color: var(--map-pine);
  font-weight: 500;
}

.map-color-toggle i {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.16);
}

.map-color-toggle.active {
  background: var(--map-pine);
  border-color: var(--map-pine);
  color: #fffdf6;
  font-weight: 500;
}

/* 16px + 40px + 8px = 64px：左右两列悬浮控件底边与间距像素级严格齐平 */
.map-narrate-toggle {
  position: absolute;
  top: 64px;
  left: var(--sp-4);
  z-index: 400;
  height: 40px;
  box-sizing: border-box;
  padding: 0 var(--sp-3);
  border-radius: 4px;
  border: 1px solid rgba(181, 141, 77, 0.52);
  background: rgba(248, 244, 234, 0.94);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  box-shadow: 0 4px 12px rgba(22, 51, 41, 0.14);
  font-size: 12px;
  color: var(--map-pine);
  font-weight: 500;
}

.map-narrate-toggle.active {
  background: var(--map-gold);
  border-color: var(--map-gold);
  color: #152b23;
  font-weight: 600;
}

.map-geo-tip {
  position: absolute;
  top: 112px;
  left: var(--sp-4);
  z-index: 400;
  max-width: 60%;
  padding: var(--sp-1) var(--sp-2);
  border-radius: 4px;
  background: rgba(166, 64, 50, 0.92);
  color: #fffdf6;
  font-size: 11px;
}

/* 缩放控件与右侧底图切换严格对齐 16px 右轨、下方精确 8px 间距（top: 64px） */
.map-tool.map-workspace :deep(.leaflet-top.leaflet-left) {
  top: 64px;
  left: auto;
  right: var(--sp-4);
}

.map-tool.map-workspace :deep(.leaflet-control-zoom) {
  margin: 0 !important;
  border: 1px solid rgba(181, 141, 77, 0.52);
  border-radius: 4px;
  overflow: hidden;
  box-shadow: 0 4px 12px rgba(22, 51, 41, 0.14);
}

.map-tool.map-workspace :deep(.leaflet-control-zoom a) {
  width: 40px;
  height: 40px;
  line-height: 38px;
  font-size: 20px;
  color: var(--map-pine);
  background: rgba(248, 244, 234, 0.94);
  border-bottom-color: rgba(181, 141, 77, 0.34);
}

/* 合规底图声明停靠为全宽宣纸浅页脚条，彻底隔离抽屉底边与底图碎字 */
.map-tool.map-workspace :deep(.leaflet-bottom.leaflet-right) {
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 420;
}

.map-tool.map-workspace :deep(.leaflet-control-attribution) {
  width: 100%;
  box-sizing: border-box;
  margin: 0 !important;
  padding: 4px var(--sp-4);
  min-height: 24px;
  background: rgba(248, 244, 234, 0.95) !important;
  border-top: 1px solid rgba(181, 141, 77, 0.28);
  color: var(--map-muted);
  font-size: 11px;
  line-height: 16px;
  text-align: right;
}

/* 图例停靠于抽屉上方 12px，绝不被底部抽屉遮挡 */
.map-legend {
  position: absolute;
  left: var(--sp-4);
  bottom: max(96px, calc(env(safe-area-inset-bottom) + 96px));
  z-index: 400;
  display: flex;
  flex-wrap: wrap;
  gap: var(--sp-1) var(--sp-3);
  max-width: 76%;
  padding: var(--sp-2) var(--sp-3);
  border-radius: 4px;
  border: 1px solid rgba(181, 141, 77, 0.48);
  background: rgba(248, 244, 234, 0.94);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  box-shadow: 0 4px 12px rgba(22, 51, 41, 0.12);
  font-size: 11.5px;
  color: var(--map-ink);
}

.map-legend i {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 2px;
  margin-right: var(--sp-1);
}

/* 底部宣纸信息抽屉：停靠于 24px 声明条上方 12px（bottom: 36px），完整容纳四区客流零裁切 */
.map-info-panel {
  position: absolute;
  z-index: 500;
  left: max(var(--sp-4), env(safe-area-inset-left));
  right: max(var(--sp-4), env(safe-area-inset-right));
  bottom: max(36px, calc(env(safe-area-inset-bottom) + 36px));
  max-height: min(64%, 520px);
  overflow: auto;
  overscroll-behavior: contain;
  border: 1px solid rgba(181, 141, 77, 0.52);
  border-radius: 4px;
  background: var(--map-paper);
  color: var(--map-ink);
  box-shadow: 0 12px 32px rgba(10, 22, 17, 0.22);
}

.map-info-panel:not([open]) {
  max-height: none;
}

.map-info-panel > summary {
  min-height: 48px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3);
  padding: var(--sp-3) var(--sp-4);
  cursor: pointer;
  list-style: none;
  font-family: "Folio XiaoWei", "Noto Serif SC", serif;
  font-size: 16px;
  font-weight: 400;
  font-synthesis: none;
  letter-spacing: 0.08em;
  color: #fffdf6;
  background: linear-gradient(180deg, #163026 0%, #1d3d31 100%);
}

.map-info-panel > summary::-webkit-details-marker {
  display: none;
}

.map-info-panel > summary span:last-child {
  color: #ffebc0;
  font-family: "PingFang SC", "Noto Sans SC", sans-serif;
  font-size: 12px;
  font-weight: 500;
}

.map-drawer-state em {
  font-style: normal;
}

.map-info-panel:not([open]) .state-open,
.map-info-panel[open] .state-closed {
  display: none;
}

.map-info-panel[open] > summary {
  position: sticky;
  top: 0;
  z-index: 2;
  border-bottom: 1.5px solid var(--map-gold);
}

.map-info-content {
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
  padding: var(--sp-4) var(--sp-4) var(--sp-6);
}

.map-drawer-fade {
  position: sticky;
  bottom: 0;
  height: 24px;
  margin-top: -24px;
  pointer-events: none;
  background: linear-gradient(to bottom, rgba(246, 243, 235, 0) 0%, var(--map-paper) 92%);
  z-index: 2;
}

.map-info-content > * {
  margin: 0 !important;
}

/* 选点浮卡：严格对齐 16px 左右边线，标题与描述 8px，卡内 12px 16px */
.map-place-card {
  position: absolute;
  z-index: 450;
  left: var(--sp-4);
  right: var(--sp-4);
  bottom: max(96px, calc(env(safe-area-inset-bottom) + 96px));
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  padding: var(--sp-3) var(--sp-4);
  border: 1px solid rgba(207, 165, 98, 0.48);
  border-radius: 4px;
  background: rgba(252, 250, 244, 0.96);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  color: var(--map-ink);
  box-shadow: 0 8px 24px rgba(10, 22, 17, 0.18);
}

.map-place-card > div {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}

.map-place-card strong {
  font-family: "Folio XiaoWei", "Noto Serif SC", serif;
  font-size: 16px;
  font-weight: 400;
  color: var(--map-pine);
}

.map-place-card p {
  margin: 0;
  color: var(--map-muted);
  font-size: 12px;
  line-height: 1.45;
}

.map-place-card button {
  min-width: 64px;
  min-height: 40px;
  border: 1px solid var(--map-pine);
  border-radius: 2px;
  padding: var(--sp-2) var(--sp-3);
  background: var(--map-pine);
  color: #fffdf6;
  font-family: "Folio XiaoWei", "Noto Serif SC", serif;
  letter-spacing: 0.08em;
}

/* 实时指标四宫格：组内 8px 间距，卡内 12px 内距 */
.map-live {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--sp-2);
}

.map-live-item {
  padding: var(--sp-2) var(--sp-3);
  border-radius: 2px;
  border: 1px solid var(--map-line);
  background: var(--map-card);
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  min-width: 0;
}

.map-live-item--span {
  grid-column: 1 / -1;
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
}

.map-live-item .k {
  font-size: 11px;
  color: var(--map-muted);
  white-space: nowrap;
}

.map-live-item .v {
  font-size: 13px;
  font-weight: 600;
  color: var(--map-ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.map-live-item .v.warn {
  color: #a64032;
}

.map-live-item .live-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  margin-right: var(--sp-1);
  border-radius: 50%;
  vertical-align: middle;
  box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.14);
}

.map-weather-fallback {
  margin: -8px 0 0 !important;
  font-size: 11.5px;
  line-height: 1.45;
  color: var(--map-muted);
}

.map-bars {
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
}

.map-bar {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  font-size: 12px;
}

.map-bar-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--map-muted);
  margin: 0;
}

.map-bar-label {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  color: var(--map-ink);
  font-weight: 500;
}

.zone-swatch {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 2px;
  flex: 0 0 auto;
}

.map-bar-top b {
  color: var(--map-ink);
  font-variant-numeric: tabular-nums;
}

.map-bar-track {
  height: 4px;
  border-radius: 2px;
  background: var(--map-soft);
  overflow: hidden;
}

.map-bar-fill {
  height: 100%;
  border-radius: 2px;
  background: var(--map-pine);
}

.map-bar-fill.warn {
  background: linear-gradient(90deg, #d99a4e, #a64032);
}

/* 亲密原则：小节标题贴近自身内容（margin-bottom 抵消 flex 16px -> 合并后严格 8px！） */
.map-subtitle {
  margin: 0 0 -8px !important;
  font-family: "Folio XiaoWei", "Noto Serif SC", serif;
  font-size: 15px;
  font-weight: 400;
  letter-spacing: 0.08em;
  color: var(--map-pine);
}

.map-select {
  width: 100%;
  min-height: 40px;
  padding: var(--sp-2) var(--sp-3);
  border: 1px solid var(--map-line);
  border-radius: 2px;
  background: var(--map-card);
  color: var(--map-ink);
  font-size: 13px;
}

.map-route-steps {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--sp-1);
  font-size: 12px;
  color: var(--map-ink);
  line-height: 1.8;
}

.map-route-steps .arrow {
  color: var(--map-gold);
  font-size: 11px;
}

.confirmed-itinerary {
  display: grid;
  gap: var(--sp-2);
}

.confirmed-itinerary-row {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  border: 1px solid var(--map-line);
  border-radius: 2px;
  background: var(--map-card);
}

.confirmed-itinerary-row button:first-child {
  display: grid;
  flex: 1;
  min-width: 0;
  gap: var(--sp-1);
  padding: 0;
  border: 0;
  background: transparent;
  text-align: left;
  color: var(--map-ink);
}

.confirmed-itinerary-row strong {
  font-size: 12.5px;
}

.confirmed-itinerary-row small {
  font-size: 11px;
  color: var(--map-muted);
}

.confirmed-itinerary-row button:last-child:not(:first-child) {
  padding: var(--sp-1) var(--sp-2);
  border: 1px solid var(--map-pine);
  border-radius: 2px;
  background: var(--map-card);
  color: var(--map-pine);
  font-size: 11.5px;
}

.map-poi-list {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  max-height: 224px;
  overflow-y: auto;
  scrollbar-width: thin;
}

.map-poi {
  display: flex;
  gap: var(--sp-2);
  align-items: flex-start;
  text-align: left;
  padding: var(--sp-2) var(--sp-3);
  border: 1px solid var(--map-line);
  border-radius: 2px;
  background: var(--map-card);
}

.map-poi:hover {
  border-color: var(--map-gold);
  background: var(--map-soft);
}

.map-poi.active {
  border-color: var(--map-gold);
  background: #f3ead6;
}

.map-poi .poi-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 4px;
  color: #fcfaf4;
  flex: 0 0 auto;
  margin-top: 2px;
}

.map-poi .poi-badge :deep(svg) {
  display: block;
}

.map-poi .info {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}

.map-poi .info strong {
  font-size: 13px;
  color: var(--map-pine);
}

.map-poi .info small {
  font-size: 11.5px;
  color: var(--map-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.map-note {
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--map-muted);
}

.map-narrate-bar {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  font-size: 12px;
  color: var(--map-muted);
}

.map-narrate-bar button {
  min-height: 32px;
  padding: var(--sp-1) var(--sp-3);
  border-radius: 2px;
  border: 1px solid var(--map-pine);
  background: var(--map-card);
  color: var(--map-pine);
  font-size: 12px;
}

.map-info-content .tool-primary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--sp-1);
  min-height: 44px;
  border-radius: 2px;
  background: var(--map-pine);
  color: #fffdf6;
  font-family: "Folio XiaoWei", "Noto Serif SC", serif;
  font-weight: 400;
  letter-spacing: 0.1em;
  box-shadow: none;
}

@media (max-height: 520px) and (orientation: landscape) {
  .map-info-panel[open] {
    max-height: 44%;
  }

  .map-info-panel > summary {
    min-height: 44px;
  }

  .map-tool.map-workspace :deep(.leaflet-top.leaflet-left) {
    top: 56px;
  }
}
</style>

<style>
/* Leaflet 自定义标记（单色宣纸细线矢量图标，告别彩色系统 Emoji） */
.map-pin { display: flex; align-items: center; justify-content: center; width: 24px; height: 24px; border-radius: 50% 50% 50% 2px; transform: rotate(-45deg); background: #2d5a4b; border: 1.5px solid #fcfaf4; box-shadow: 0 2px 6px rgba(14, 30, 24, 0.32); color: #fcfaf4; }
.map-pin span { transform: rotate(45deg); display: flex; align-items: center; justify-content: center; line-height: 1; }
.map-pin span svg { display: block; }
.map-pin.zone-houshan { background: #7a5230; }
.map-pin.zone-huqu { background: #2f7d7d; }
.map-pin.zone-guangchang { background: #8b6d2b; }
.itinerary-pin { display: grid; place-items: center; width: 24px; height: 24px; border: 1.5px solid #fcfaf4; border-radius: 50%; background: #b45f35; color: #fcfaf4; font-size: 12px; font-weight: 700; box-shadow: 0 2px 6px rgba(14, 30, 24, 0.32); }
.leaflet-tooltip.map-tip { font-size: 11.5px; padding: 4px 8px; border-radius: 4px; background: rgba(252, 250, 244, 0.96); color: #163329; border: 1px solid rgba(181, 141, 77, 0.45); box-shadow: 0 4px 12px rgba(14, 30, 24, 0.14); }
</style>
