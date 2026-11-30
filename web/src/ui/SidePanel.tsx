import React, { useId, useRef } from "react";
import { X } from "lucide-react";
import { cn } from "./cn";
import { Portal, useBodyScrollLock, useEscapeKey, useFocusTrap } from "./overlay";
import { ScrollArea } from "./ScrollArea";

export interface SidePanelProps {
  open: boolean;
  onClose: () => void;
  title: React.ReactNode;
  description?: React.ReactNode;
  children?: React.ReactNode;
  footer?: React.ReactNode;
  className?: string;
}

/**
 * A panel that slides in from the right (Batch 10 C: a calendar day's details). Full width on
 * a phone. Escape, the backdrop and the close button close it; focus stays inside while open.
 */
export const SidePanel: React.FC<SidePanelProps> = ({ open, onClose, title, description, children, footer, className }) => {
  const titleId = useId();
  const panelRef = useRef<HTMLDivElement>(null);
  useEscapeKey(onClose, open);
  useFocusTrap(panelRef, open);
  useBodyScrollLock(open);
  if (!open) return null;
  return (
    <Portal>
      <div className="fixed inset-0 z-fw-modal flex justify-end">
        <div className="fw-animate-fade absolute inset-0 bg-fw-overlay/30" aria-hidden="true" onClick={onClose} />
        <div
          ref={panelRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby={titleId}
          tabIndex={-1}
          className={cn(
            "relative flex h-full w-full max-w-md flex-col border-l border-fw-border bg-fw-surface shadow-fw-lg focus:outline-none",
            className,
          )}
        >
          <div className="flex items-start justify-between gap-3 border-b border-fw-border px-4 py-3">
            <div className="min-w-0">
              <h2 id={titleId} className="text-fw-lg font-semibold text-fw-text">
                {title}
              </h2>
              {description && <div className="mt-0.5 text-fw-sm text-fw-text-muted">{description}</div>}
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="-mr-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-fw-md text-fw-text-subtle hover:bg-fw-muted hover:text-fw-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fw-focus"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <ScrollArea className="flex-1 px-4 py-3 text-fw-base text-fw-text">{children}</ScrollArea>
          {footer && (
            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-fw-border px-4 py-2.5">{footer}</div>
          )}
        </div>
      </div>
    </Portal>
  );
};
