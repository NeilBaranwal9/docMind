"use client";

import React, { useState } from "react";
import { Upload, X } from "lucide-react";
import { uploadDocument } from "@/lib/api";
import { useDocMind } from "@/components/DocMindProvider";
import type { DocumentRecord } from "@/lib/types";

interface UploadModalProps {
  open: boolean;
  existingDocs: DocumentRecord[];
  onClose: () => void;
  onUploaded: () => void;
}

const ROLE_TAGS = ["public_employee", "engineering", "legal", "executive"];

export function UploadModal({ open, existingDocs, onClose, onUploaded }: UploadModalProps) {
  const { token } = useDocMind();
  const [docCode, setDocCode] = useState("");
  const [version, setVersion] = useState("v1");
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("HR");
  const [effectiveFrom, setEffectiveFrom] = useState("2026-04-01");
  const [effectiveTo, setEffectiveTo] = useState("");
  const [supersedesId, setSupersedesId] = useState("");
  const [selectedRoles, setSelectedRoles] = useState<string[]>(["public_employee"]);
  const [file, setFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const toggleRole = (tag: string) => {
    setSelectedRoles((prev) =>
      prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag],
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !file) {
      setError("Please select a valid PDF file.");
      return;
    }
    if (selectedRoles.length === 0) {
      setError("Select at least one authorized role tag.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("doc_code", docCode.trim());
      fd.append("version", version.trim());
      fd.append("title", title.trim());
      fd.append("category", category);
      fd.append("access_roles", selectedRoles.join(","));
      fd.append("effective_from", effectiveFrom);
      if (effectiveTo.trim()) fd.append("effective_to", effectiveTo.trim());
      if (supersedesId) fd.append("supersedes_doc_id", supersedesId);

      await uploadDocument(token, fd);
      onUploaded();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
      <div className="w-full max-w-lg rounded-[6px] border border-strong bg-surface shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-subtle bg-elevated px-4 py-3">
          <div className="flex items-center gap-2 font-mono text-[12px] font-semibold text-ink-primary">
            <Upload className="w-4 h-4 text-cite" />
            <span>Ingest Policy or Amendment PDF</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-ink-muted hover:text-ink-primary"
            aria-label="Close modal"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="p-4 space-y-3 text-[12px]">
          {error && (
            <div className="rounded-[4px] border border-restricted/50 bg-restricted/10 px-3 py-2 font-mono text-[11px] text-restricted">
              {error}
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="font-mono text-[10.5px] text-ink-secondary">Doc Code *</span>
              <input
                required
                value={docCode}
                onChange={(e) => setDocCode(e.target.value)}
                placeholder="POL-SEC-010"
                className="w-full rounded-[4px] border border-subtle bg-canvas px-2.5 py-1.5 font-mono text-ink-primary outline-none focus:border-cite"
              />
            </label>
            <label className="space-y-1">
              <span className="font-mono text-[10.5px] text-ink-secondary">Version *</span>
              <input
                required
                value={version}
                onChange={(e) => setVersion(e.target.value)}
                placeholder="v1"
                className="w-full rounded-[4px] border border-subtle bg-canvas px-2.5 py-1.5 font-mono text-ink-primary outline-none focus:border-cite"
              />
            </label>
          </div>

          <label className="block space-y-1">
            <span className="font-mono text-[10.5px] text-ink-secondary">Document Title *</span>
            <input
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="API Key & Token Rotation Standard"
              className="w-full rounded-[4px] border border-subtle bg-canvas px-2.5 py-1.5 text-ink-primary outline-none focus:border-cite"
            />
          </label>

          <div className="grid grid-cols-3 gap-2.5">
            <label className="space-y-1">
              <span className="font-mono text-[10.5px] text-ink-secondary">Category</span>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="w-full rounded-[4px] border border-subtle bg-canvas px-2 py-1.5 font-mono text-ink-primary outline-none"
              >
                {["HR", "Security", "Legal", "Contract", "Executive", "Engineering"].map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="font-mono text-[10.5px] text-ink-secondary">Effective From *</span>
              <input
                required
                type="date"
                value={effectiveFrom}
                onChange={(e) => setEffectiveFrom(e.target.value)}
                className="w-full rounded-[4px] border border-subtle bg-canvas px-2 py-1.5 font-mono text-ink-primary outline-none [color-scheme:dark]"
              />
            </label>
            <label className="space-y-1">
              <span className="font-mono text-[10.5px] text-ink-secondary">Effective To</span>
              <input
                type="date"
                value={effectiveTo}
                onChange={(e) => setEffectiveTo(e.target.value)}
                className="w-full rounded-[4px] border border-subtle bg-canvas px-2 py-1.5 font-mono text-ink-primary outline-none [color-scheme:dark]"
              />
            </label>
          </div>

          <label className="block space-y-1">
            <span className="font-mono text-[10.5px] text-ink-secondary">
              Supersedes Prior Version (Optional)
            </span>
            <select
              value={supersedesId}
              onChange={(e) => setSupersedesId(e.target.value)}
              className="w-full rounded-[4px] border border-subtle bg-canvas px-2.5 py-1.5 font-mono text-ink-primary outline-none"
            >
              <option value="">None (Standalone / Baseline)</option>
              {existingDocs.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.doc_code} {d.version} — {d.title}
                </option>
              ))}
            </select>
          </label>

          <div className="space-y-1.5">
            <span className="font-mono text-[10.5px] text-ink-secondary block">
              PostgreSQL RLS Access Roles *
            </span>
            <div className="flex flex-wrap gap-2">
              {ROLE_TAGS.map((tag) => {
                const checked = selectedRoles.includes(tag);
                return (
                  <button
                    key={tag}
                    type="button"
                    onClick={() => toggleRole(tag)}
                    className={`rounded-[4px] border px-2.5 py-1 font-mono text-[11px] transition-colors ${
                      checked
                        ? "border-cite bg-cite/20 text-cite font-semibold"
                        : "border-subtle bg-canvas text-ink-secondary"
                    }`}
                  >
                    {tag}
                  </button>
                );
              })}
            </div>
          </div>

          <label className="block space-y-1">
            <span className="font-mono text-[10.5px] text-ink-secondary">PDF File *</span>
            <input
              required
              type="file"
              accept="application/pdf,.pdf"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="w-full rounded-[4px] border border-subtle bg-canvas px-2.5 py-1.5 font-mono text-[11px] text-ink-secondary file:mr-3 file:rounded-[3px] file:border-0 file:bg-elevated file:px-2 file:py-1 file:text-ink-primary"
            />
          </label>

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-subtle">
            <button
              type="button"
              onClick={onClose}
              className="rounded-[4px] border border-subtle bg-elevated px-3 py-1.5 font-mono text-[11px] text-ink-secondary hover:text-ink-primary"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-[4px] border border-cite/50 bg-cite/20 px-3 py-1.5 font-mono text-[11px] font-semibold text-cite hover:bg-cite/30 disabled:opacity-50"
            >
              {submitting ? "Parsing & Indexing..." : "Upload & Index"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
