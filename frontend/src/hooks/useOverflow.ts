import { useEffect, useState, type RefObject } from "react";

/** True when the element's content scrolls, so it can be made keyboard-focusable (WCAG 2.1.1). */
export function useOverflow(ref: RefObject<HTMLElement | null>): boolean {
  const [overflowing, setOverflowing] = useState(false);
  useEffect(() => {
    const element = ref.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const check = () =>
      setOverflowing(element.scrollHeight > element.clientHeight + 1 || element.scrollWidth > element.clientWidth + 1);
    const observer = new ResizeObserver(check);
    observer.observe(element);
    Array.from(element.children).forEach((child) => observer.observe(child));
    check();
    return () => observer.disconnect();
  });
  return overflowing;
}
