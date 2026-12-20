"use client";

import { useEffect, useRef } from "react";

export default function NeonPointer() {
  const pointer = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const media = window.matchMedia("(pointer: fine) and (prefers-reduced-motion: no-preference)");
    if (!media.matches) return;
    const node = pointer.current;
    if (!node) return;

    let frame = 0;
    let x = -100;
    let y = -100;
    const move = (event: PointerEvent) => {
      x = event.clientX;
      y = event.clientY;
      const target = event.target;
      const usingMapCursor = target instanceof Element && Boolean(target.closest(".traffic-map"));
      node.classList.toggle("map-native", usingMapCursor);
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        node.style.transform = `translate3d(${x}px, ${y}px, 0)`;
        frame = 0;
      });
    };
    const show = () => node.classList.add("visible");
    const hide = () => node.classList.remove("visible");
    window.addEventListener("pointermove", move, { passive: true });
    document.documentElement.addEventListener("pointerenter", show);
    document.documentElement.addEventListener("pointerleave", hide);
    return () => {
      window.removeEventListener("pointermove", move);
      document.documentElement.removeEventListener("pointerenter", show);
      document.documentElement.removeEventListener("pointerleave", hide);
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, []);

  return <div ref={pointer} className="neon-pointer" aria-hidden="true"><span/></div>;
}
