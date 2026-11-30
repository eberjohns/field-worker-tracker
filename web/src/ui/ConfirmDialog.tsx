import React, { useEffect, useRef, useState } from "react";
import { AlertCircle } from "lucide-react";
import { Button } from "./Button";
import { Modal } from "./Modal";
import { TextArea, TextField } from "./TextField";

export type ConfirmVariant = "default" | "destructive";

export interface ConfirmInput {
  label: string;
  placeholder?: string;
  /** A reason box rather than a one-line field. */
  multiline?: boolean;
  /** The confirm button stays disabled until something is typed. */
  required?: boolean;
  initialValue?: string;
}

export interface ConfirmOptions {
  title: string;
  message?: React.ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: ConfirmVariant;
  /** Ask for text (a reason, a name) before confirming. */
  input?: ConfirmInput;
  /** The confirm button stays disabled until exactly this text is typed (e.g. "RESET"). */
  requireText?: string;
}

export interface ConfirmDialogProps extends ConfirmOptions {
  open: boolean;
  /** Shows a spinner on the confirm button and blocks closing. */
  busy?: boolean;
  /** With `input`, receives the typed text. */
  onConfirm: (text: string) => void;
  onCancel: () => void;
}

/** True when the confirm button may be pressed. */
export function canConfirm(options: Pick<ConfirmOptions, "input" | "requireText">, text: string): boolean {
  if (options.requireText !== undefined) return text.trim() === options.requireText;
  if (options.input?.required) return text.trim().length > 0;
  return true;
}

/** The icon of the alert-style dialogs: a symbol in a soft circle. */
export const DialogIcon: React.FC<{ tone: "success" | "warning" | "danger"; children: React.ReactNode }> = ({
  tone,
  children,
}) => (
  <span
    aria-hidden="true"
    className={
      tone === "success"
        ? "flex h-12 w-12 items-center justify-center rounded-full bg-fw-success-soft text-fw-success"
        : tone === "warning"
          ? "flex h-12 w-12 items-center justify-center rounded-full bg-fw-warning-soft text-fw-warning"
          : "flex h-12 w-12 items-center justify-center rounded-full bg-fw-danger-soft text-fw-danger"
    }
  >
    {children}
  </span>
);

/**
 * "Are you sure?" with two buttons (the confirm dialog of the Batch 10 C mockups: a warning icon,
 * the question, what it does, Cancel and the action). The destructive variant has a red action
 * button and puts focus on Cancel, so Enter never deletes by accident. `requireText` makes the
 * user type a word (DEACTIVATE, RESET, APPROVE...) first: irreversible actions only.
 */
export const ConfirmDialog: React.FC<ConfirmDialogProps> = ({
  open,
  busy = false,
  onConfirm,
  onCancel,
  title,
  message,
  confirmLabel,
  cancelLabel = "Cancel",
  variant = "default",
  input,
  requireText,
}) => {
  const [text, setText] = useState(input?.initialValue ?? "");
  const cancelRef = useRef<HTMLButtonElement>(null);
  const fieldRef = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  useEffect(() => {
    if (open) setText(input?.initialValue ?? "");
  }, [open, input?.initialValue]);

  const destructive = variant === "destructive";
  const asksText = Boolean(input || requireText !== undefined);
  const ok = canConfirm({ input, requireText }, text);
  const submit = () => {
    if (ok && !busy) onConfirm(text.trim());
  };

  return (
    <Modal
      open={open}
      onClose={onCancel}
      title={title}
      size="sm"
      layout="alert"
      icon={
        <DialogIcon tone="warning">
          <AlertCircle className="h-6 w-6" />
        </DialogIcon>
      }
      description={message ?? (destructive ? "This cannot be undone." : undefined)}
      dismissible={!busy}
      initialFocusRef={(asksText ? fieldRef : destructive ? cancelRef : undefined) as React.RefObject<HTMLElement> | undefined}
      footer={
        <>
          <Button ref={cancelRef} onClick={onCancel} disabled={busy}>
            {cancelLabel}
          </Button>
          <Button variant={destructive ? "destructive" : "primary"} onClick={submit} disabled={!ok} loading={busy}>
            {confirmLabel ?? (destructive ? "Delete" : "Confirm")}
          </Button>
        </>
      }
    >
      {asksText && (
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        {input &&
          (input.multiline ? (
            <TextArea
              ref={fieldRef}
              label={input.label}
              placeholder={input.placeholder}
              required={input.required}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          ) : (
            <TextField
              ref={fieldRef}
              label={input.label}
              placeholder={input.placeholder}
              required={input.required}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          ))}
        {!input && requireText !== undefined && (
          <TextField
            ref={fieldRef}
            label={
              <>
                Type <span className="font-mono font-semibold text-fw-text">{requireText}</span> to confirm
              </>
            }
            placeholder={`Type ${requireText}`}
            autoComplete="off"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        )}
      </form>
      )}
    </Modal>
  );
};
