import React from "react";
import { X, StickyNote, AlertCircle } from "lucide-react";

export default function NoteCitationDrawer({ notes = [], selectedNoteId, onClose }) {
  if (!selectedNoteId) return null;

  const focused = notes.find((n) => n.note_id === selectedNoteId);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink/30 backdrop-blur-[1px]">
      <div className="w-full max-w-md bg-paper border-l border-rule h-full flex flex-col shadow-xl">
        <div className="px-5 py-4 border-b border-rule bg-sheet flex items-center justify-between">
          <div className="flex items-center gap-2">
            <StickyNote className="w-4 h-4 text-cobalt" />
            <h3 className="font-serif text-lg font-semibold text-ink">
              Cited Support Note
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1 rounded-sm border border-rule hover:bg-parchment text-slateInk"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 overflow-y-auto flex-1 space-y-4">
          <div className="px-3 py-2 border border-ochre/30 bg-ochreWash/60 rounded-sm text-[11.5px] text-ochre flex items-start gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>
              Synthetic corpus disclosure: support notes are template-generated
              (<code className="font-mono">seed=20260101</code>) and joined by
              <code className="font-mono"> user_id</code> to public{" "}
              <code className="font-mono">thelook_ecommerce.users</code>.
            </span>
          </div>

          {focused ? (
            <div className="border border-rule bg-sheet rounded-sm p-4 space-y-3">
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs font-semibold text-cobalt bg-cobaltWash px-2 py-0.5 rounded-sm border border-cobalt/30">
                  {focused.note_id}
                </span>
                <span className="font-mono text-xs text-slateInk">
                  user_id: {focused.user_id}
                </span>
              </div>
              <div className="flex items-center gap-2 text-[11px] font-mono text-mutedInk">
                <span className="px-1.5 py-0.5 bg-parchment rounded-sm text-ink">
                  {focused.category}
                </span>
                <span>{focused.created_at}</span>
                {focused.distance !== undefined && (
                  <span>dist: {Number(focused.distance).toFixed(4)}</span>
                )}
              </div>
              <p className="text-[14px] leading-relaxed text-ink">
                {focused.text}
              </p>
            </div>
          ) : (
            <div className="border border-rule bg-sheet rounded-sm p-4 text-[13px] text-slateInk">
              Note <code className="font-mono">{selectedNoteId}</code> was cited in the answer.
            </div>
          )}

          {notes.length > 1 && (
            <div className="space-y-2 pt-2">
              <div className="font-mono text-[10px] uppercase tracking-wider text-mutedInk">
                All Retrieved Notes ({notes.length})
              </div>
              {notes.map((n) => (
                <div
                  key={n.note_id}
                  className={`border rounded-sm p-3 text-[12.5px] ${
                    n.note_id === selectedNoteId
                      ? "border-cobalt bg-cobaltWash/30"
                      : "border-rule bg-sheet"
                  }`}
                >
                  <div className="flex items-center justify-between font-mono text-[11px] text-slateInk mb-1">
                    <span className="font-semibold text-ink">{n.note_id}</span>
                    <span>user {n.user_id} · {n.category}</span>
                  </div>
                  <p className="text-ink leading-snug">{n.text}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
