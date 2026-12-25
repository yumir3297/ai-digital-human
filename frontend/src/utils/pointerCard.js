/**
 * 轻量化游标/触控追光与微倾卡片驱动器（事件委托，零额外重排）。
 * - 桌面细指针：实时追踪光标坐标写入 --px / --py，并施加克制的 3D 微倾（±3.5deg）
 * - 手机粗指针：响应 touchstart / touchmove 跟随手指移动柔光斑并轻压反馈，touchend 立即复位避免粘滞 hover
 * - 严格尊重 prefers-reduced-motion
 */
export function attachPointerCards(rootEl, selector = "[data-pointer-card]") {
  if (!rootEl || typeof window === "undefined") return () => {};

  const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
  const isCoarsePointer = window.matchMedia?.("(hover: none) and (pointer: coarse)")?.matches;

  let activeCard = null;
  let rafId = 0;
  let pending = null;

  function resetCard(card) {
    if (!card) return;
    card.classList.remove("is-pointer-active");
    card.style.removeProperty("--tilt-x");
    card.style.removeProperty("--tilt-y");
  }

  function applyPointer() {
    rafId = 0;
    if (!pending) return;
    const { card, clientX, clientY, coarse } = pending;
    pending = null;
    if (!card || !card.isConnected) return;

    const rect = card.getBoundingClientRect();
    if (!rect.width || !rect.height) return;

    const x = Math.max(0, Math.min(rect.width, clientX - rect.left));
    const y = Math.max(0, Math.min(rect.height, clientY - rect.top));
    card.style.setProperty("--px", `${x.toFixed(1)}px`);
    card.style.setProperty("--py", `${y.toFixed(1)}px`);

    if (!reducedMotion && !coarse) {
      const nx = (x / rect.width) * 2 - 1;
      const ny = (y / rect.height) * 2 - 1;
      const maxTilt = Number(card.dataset.tiltMax || 3.4);
      card.style.setProperty("--tilt-x", `${(-ny * maxTilt).toFixed(2)}deg`);
      card.style.setProperty("--tilt-y", `${(nx * maxTilt).toFixed(2)}deg`);
    }
    card.classList.add("is-pointer-active");
  }

  function scheduleUpdate(card, clientX, clientY, coarse) {
    if (activeCard && activeCard !== card) resetCard(activeCard);
    activeCard = card;
    pending = { card, clientX, clientY, coarse };
    if (!rafId) rafId = requestAnimationFrame(applyPointer);
  }

  function onPointerMove(event) {
    if (isCoarsePointer && event.pointerType === "touch") return;
    const card = event.target?.closest?.(selector);
    if (!card) {
      if (activeCard) {
        resetCard(activeCard);
        activeCard = null;
      }
      return;
    }
    scheduleUpdate(card, event.clientX, event.clientY, false);
  }

  function onPointerLeave() {
    if (activeCard) {
      resetCard(activeCard);
      activeCard = null;
    }
  }

  function onTouchStart(event) {
    const touch = event.touches?.[0];
    const card = event.target?.closest?.(selector);
    if (!touch || !card) return;
    scheduleUpdate(card, touch.clientX, touch.clientY, true);
  }

  function onTouchMove(event) {
    const touch = event.touches?.[0];
    if (!touch || !activeCard) return;
    scheduleUpdate(activeCard, touch.clientX, touch.clientY, true);
  }

  function onTouchEnd() {
    if (activeCard) {
      const closing = activeCard;
      activeCard = null;
      setTimeout(() => resetCard(closing), 220);
    }
  }

  rootEl.addEventListener("pointermove", onPointerMove, { passive: true });
  rootEl.addEventListener("pointerleave", onPointerLeave, { passive: true });
  rootEl.addEventListener("touchstart", onTouchStart, { passive: true });
  rootEl.addEventListener("touchmove", onTouchMove, { passive: true });
  rootEl.addEventListener("touchend", onTouchEnd, { passive: true });
  rootEl.addEventListener("touchcancel", onTouchEnd, { passive: true });

  return () => {
    if (rafId) cancelAnimationFrame(rafId);
    resetCard(activeCard);
    rootEl.removeEventListener("pointermove", onPointerMove);
    rootEl.removeEventListener("pointerleave", onPointerLeave);
    rootEl.removeEventListener("touchstart", onTouchStart);
    rootEl.removeEventListener("touchmove", onTouchMove);
    rootEl.removeEventListener("touchend", onTouchEnd);
    rootEl.removeEventListener("touchcancel", onTouchEnd);
  };
}
