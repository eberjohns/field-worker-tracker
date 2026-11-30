import React from "react";
import { Check, X } from "lucide-react";
import { Button } from "./Button";
import { DialogIcon } from "./ConfirmDialog";
import { FieldErrorList } from "./AlertBanner";
import type { FieldError } from "./errors";
import { Modal } from "./Modal";

export type StatusDialogTone = "success" | "error";

/** What a success or error dialog says (Batch 10 C mockups). */
export interface StatusDialogOptions {
  title: string;
  message?: React.ReactNode;
  /** Error dialogs: the server's field errors from a 422, listed in a red box. */
  fields?: readonly FieldError[];
  /** The main button: "Done" (success) or "Try again" (error) by default. */
  primaryLabel?: string;
  /** An optional second button, e.g. "View details". */
  secondaryLabel?: string;
}

export type StatusDialogChoice = "primary" | "secondary" | null;

export interface StatusDialogProps extends StatusDialogOptions {
  open: boolean;
  tone: StatusDialogTone;
  onChoose: (choice: StatusDialogChoice) => void;
}

/** The labels a dialog shows by default; pure so it can be tested. */
export function statusDialogLabels(
  tone: StatusDialogTone,
  options: Pick<StatusDialogOptions, "primaryLabel" | "secondaryLabel">,
): { primary: string; secondary?: string } {
  return {
    primary: options.primaryLabel ?? (tone === "success" ? "Done" : "Try again"),
    secondary: options.secondaryLabel,
  };
}

/**
 * Success: a green check, what happened, an optional secondary action and "Done".
 * Error: a red cross, what failed, the field errors of a 422 and "Try again".
 * Closing with the corner button, Escape or the backdrop resolves to null.
 */
export const StatusDialog: React.FC<StatusDialogProps> = ({
  open,
  tone,
  onChoose,
  title,
  message,
  fields,
  primaryLabel,
  secondaryLabel,
}) => {
  const labels = statusDialogLabels(tone, { primaryLabel, secondaryLabel });
  const success = tone === "success";
  return (
    <Modal
      open={open}
      onClose={() => onChoose(null)}
      title={title}
      size="sm"
      layout="alert"
      icon={
        <DialogIcon tone={success ? "success" : "danger"}>
          {success ? <Check className="h-6 w-6" strokeWidth={3} /> : <X className="h-6 w-6" strokeWidth={3} />}
        </DialogIcon>
      }
      description={message}
      footer={
        <>
          {labels.secondary && <Button onClick={() => onChoose("secondary")}>{labels.secondary}</Button>}
          {/* Green "Done" on success, red "Try again" on error (Batch 10 C mockups). */}
          <Button
            variant={success ? "primary" : "destructive"}
            className={success ? "bg-fw-success hover:bg-fw-success/90 focus-visible:ring-fw-success" : undefined}
            onClick={() => onChoose("primary")}
          >
            {labels.primary}
          </Button>
        </>
      }
    >
      {fields && fields.length > 0 && (
        <div className="rounded-fw-lg border border-fw-danger/20 bg-fw-danger-soft px-4 py-3 text-fw-sm text-fw-danger-text">
          <FieldErrorList fields={fields} />
        </div>
      )}
    </Modal>
  );
};
