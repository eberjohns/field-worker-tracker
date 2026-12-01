import React, { useCallback, useEffect, useRef, useState } from "react";
import { cn } from "./cn";

export type FadeSide = "none" | "left" | "right" | "both";

/** Which edges have more content: the side(s) to fade. Pure, for tests. */
export function fadeSides(scrollLeft: number, clientWidth: number, scrollWidth: number, slack = 2): FadeSide {
  const left = scrollLeft > slack;
  const right = scrollLeft + clientWidth < scrollWidth - slack;
  return left && right ? "both" : left ? "left" : right ? "right" : "none";
}

/** Pixels to move for a wheel event: vertical wheels scroll the strip sideways. */
export function wheelDelta(deltaX: number, deltaY: number): number {
  return Math.abs(deltaX) > Math.abs(deltaY) ? deltaX : deltaY;
}

export interface HScrollProps extends React.HTMLAttributes<HTMLDivElement> {
  /** Extra classes for the inner row (flex, gaps, borders). */
  className?: string;
}

const DRAG_THRESHOLD = 5;

/**
 * A horizontal strip (tabs, chips) with no scrollbar: a soft fade on the side(s) that have more
 * content, and scrolling by wheel, by dragging, and by arrow keys when the strip itself has
 * focus. A focused child (a tab moved to with the keyboard) is scrolled into view.
 */
export const HScroll = React.forwardRef<HTMLDivElement, HScrollProps>(
  ({ className, children, onKeyDown, ...rest }, forwardedRef) => {
    const ref = useRef<HTMLDivElement | null>(null);
    const [fade, setFade] = useState<FadeSide>("none");
    const drag = useRef<{ x: number; left: number; moved: boolean; id: number } | null>(null);
    const [dragging, setDragging] = useState(false);

    const setRefs = (el: HTMLDivElement | null) => {
      ref.current = el;
      if (typeof forwardedRef === "function") forwardedRef(el);
      else if (forwardedRef) forwardedRef.current = el;
    };

    const update = useCallback(() => {
      const el = ref.current;
      if (el) setFade(fadeSides(el.scrollLeft, el.clientWidth, el.scrollWidth));
    }, []);

    useEffect(() => {
      const el = ref.current;
      if (!el) return;
      update();
      const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(update) : null;
      ro?.observe(el);
      for (const child of Array.from(el.children)) ro?.observe(child);
      // React's onWheel is passive; preventDefault needs a native listener.
      const onWheel = (e: WheelEvent) => {
        if (el.scrollWidth <= el.clientWidth) return;
        const d = wheelDelta(e.deltaX, e.deltaY);
        const atStart = el.scrollLeft <= 0 && d < 0;
        const atEnd = el.scrollLeft + el.clientWidth >= el.scrollWidth - 1 && d > 0;
        if (atStart || atEnd) return; // let the page scroll on
        e.preventDefault();
        el.scrollLeft += d;
      };
      el.addEventListener("wheel", onWheel, { passive: false });
      return () => {
        ro?.disconnect();
        el.removeEventListener("wheel", onWheel);
      };
    }, [update]);

    const onPointerDown = (e: React.PointerEvent) => {
      if (e.pointerType !== "mouse" || e.button !== 0 || !ref.current) return;
      drag.current = { x: e.clientX, left: ref.current.scrollLeft, moved: false, id: e.pointerId };
    };
    const onPointerMove = (e: React.PointerEvent) => {
      const d = drag.current;
      const el = ref.current;
      if (!d || !el) return;
      const dx = e.clientX - d.x;
      if (!d.moved && Math.abs(dx) < DRAG_THRESHOLD) return;
      if (!d.moved) {
        d.moved = true;
        setDragging(true);
        el.setPointerCapture?.(d.id);
      }
      el.scrollLeft = d.left - dx;
    };
    const endDrag = () => {
      const d = drag.current;
      drag.current = null;
      if (d?.moved) {
        setDragging(false);
        ref.current?.releasePointerCapture?.(d.id);
        // Swallow the click that ends a drag, so a tab under the pointer is not chosen.
        const swallow = (ev: MouseEvent) => {
          ev.stopPropagation();
          ev.preventDefault();
        };
        ref.current?.addEventListener("click", swallow, { capture: true, once: true });
        setTimeout(() => ref.current?.removeEventListener("click", swallow, { capture: true }), 0);
      }
    };

    const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
      onKeyDown?.(e);
      const el = ref.current;
      if (e.defaultPrevented || !el || e.target !== el) return;
      const step = Math.max(80, el.clientWidth * 0.6);
      if (e.key === "ArrowRight") el.scrollBy({ left: step, behavior: "smooth" });
      else if (e.key === "ArrowLeft") el.scrollBy({ left: -step, behavior: "smooth" });
      else if (e.key === "Home") el.scrollTo({ left: 0, behavior: "smooth" });
      else if (e.key === "End") el.scrollTo({ left: el.scrollWidth, behavior: "smooth" });
      else return;
      e.preventDefault();
    };

    const onFocus = (e: React.FocusEvent) => {
      if (e.target !== ref.current && e.target instanceof HTMLElement) {
        e.target.scrollIntoView?.({ block: "nearest", inline: "nearest" });
      }
    };

    const scrollable = fade !== "none";
    return (
      <div
        ref={setRefs}
        className={cn("fw-hscroll flex overflow-x-auto overflow-y-hidden", className)}
        data-fade={scrollable ? fade : undefined}
        data-dragging={dragging || undefined}
        // Focusable only when there is something to scroll, so keyboard users can reach it.
        tabIndex={scrollable ? 0 : undefined}
        onScroll={update}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onKeyDown={handleKeyDown}
        onFocus={onFocus}
        {...rest}
      >
        {children}
      </div>
    );
  },
);
HScroll.displayName = "HScroll";
