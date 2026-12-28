"use client";

import { useState } from "react";
import { copyTextToClipboard } from "@/lib/api";

interface ShareModalProps {
  url: string | null;
  onClose: () => void;
  onCopied: (msg: string) => void;
}

export function ShareModal({ url, onClose, onCopied }: ShareModalProps) {
  const [copied, setCopied] = useState(false);

  if (!url) return null;

  const handleCopy = async () => {
    await copyTextToClipboard(url);
    setCopied(true);
    onCopied("Share link copied to clipboard");
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div
      className="share-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="share-modal" role="dialog" aria-modal="true" aria-label="Share chat">
        <div className="share-modal-head">
          <h3>Share chat</h3>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}>
            ✕
          </button>
        </div>
        <p className="share-modal-sub">
          Anyone with access to this OmniSearch deployment can open this link and view the search thread.
        </p>
        <div className="share-link-row">
          <input
            type="text"
            className="share-link-input"
            value={url}
            readOnly
            aria-label="Share link"
            onFocus={(e) => e.currentTarget.select()}
          />
          <button type="button" className="primary" onClick={handleCopy}>
            {copied ? "Copied!" : "Copy link"}
          </button>
        </div>
      </div>
    </div>
  );
}
