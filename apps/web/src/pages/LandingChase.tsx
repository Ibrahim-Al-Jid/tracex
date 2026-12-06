import { useEffect, useRef } from "react";
import { makeEarthSurface, type EarthSurface } from "./landing-chase-earth";
import { chaseHeight, chaseWidth, drawLandingChase } from "./landing-chase-scene";

// Each automatic burst ends on its own. A fresh pointer entry can replay the scene.
const motionDuration = 4.4;

export function LandingChase() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || typeof ResizeObserver === "undefined") return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let visible = typeof IntersectionObserver === "undefined";
    let frame = 0;
    let last = 0;
    let time = 0;
    let until = motionDuration;
    let pan = 0;
    let targetPan = 0;
    let earth: EarthSurface | undefined;

    const paint = () => drawLandingChase(ctx, motion.matches ? 0 : time, motion.matches ? 0 : pan, earth);
    const requestFrame = () => {
      if (frame === 0 && visible && !motion.matches && time < until) frame = requestAnimationFrame(animate);
    };
    function animate(now: number) {
      frame = 0;
      if (last) time = Math.min(until, time + Math.min((now - last) / 1000, .06));
      last = time < until ? now : 0;
      pan += (targetPan - pan) * .15;
      paint();
      requestFrame();
    }
    const stop = () => {
      cancelAnimationFrame(frame);
      frame = 0;
      last = 0;
    };
    const resize = new ResizeObserver(([entry]) => {
      if (!entry) return;
      const { width, height } = entry.contentRect;
      if (!width || !height) return;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      ctx.setTransform(canvas.width / chaseWidth, 0, 0, canvas.height / chaseHeight, 0, 0);
      paint();
      requestFrame();
    });
    const intersection = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(([entry]) => {
      if (!entry) return;
      visible = entry.isIntersecting;
      if (visible) requestFrame();
      else stop();
    }, { threshold: .15 });

    const replay = (event: PointerEvent) => {
      if (event.pointerType === "touch" || motion.matches || time < until) return;
      until = time + motionDuration;
      requestFrame();
    };
    const track = (event: PointerEvent) => {
      if (event.pointerType === "touch") return;
      const bounds = canvas.getBoundingClientRect();
      if (bounds.width > 0) targetPan = ((event.clientX - bounds.left) / bounds.width - .5) * 2;
    };
    const resetPan = () => { targetPan = 0; };
    const motionChanged = () => {
      stop();
      paint();
      requestFrame();
    };

    // NASA Earth Observatory, Black Marble 2016 global color map, resized for the landing page.
    // https://science.nasa.gov/earth/earth-observatory/earth-at-night/maps/
    const nightMap = new Image();
    nightMap.onload = () => {
      earth = makeEarthSurface(canvas.ownerDocument, nightMap);
      paint();
    };
    nightMap.src = "/images/earth-night-2016.webp";

    resize.observe(canvas);
    intersection?.observe(canvas);
    canvas.addEventListener("pointerenter", replay);
    canvas.addEventListener("pointermove", track);
    canvas.addEventListener("pointerleave", resetPan);
    motion.addEventListener("change", motionChanged);

    return () => {
      stop();
      nightMap.onload = null;
      resize.disconnect();
      intersection?.disconnect();
      canvas.removeEventListener("pointerenter", replay);
      canvas.removeEventListener("pointermove", track);
      canvas.removeEventListener("pointerleave", resetPan);
      motion.removeEventListener("change", motionChanged);
    };
  }, []);

  return (
    <div className="landing-scene" aria-hidden="true">
      <canvas className="landing-chase" ref={canvasRef} width={chaseWidth} height={chaseHeight} />
    </div>
  );
}
