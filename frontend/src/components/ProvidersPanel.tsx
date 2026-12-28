"use client";

import { CAP_LABEL, STATUS_LABEL } from "@/lib/constants";
import type { ProviderInfo } from "@/types/omnisearch";
import { ProviderLogo } from "./Logos";

interface ProvidersPanelProps {
  providers: ProviderInfo[];
}

export function ProvidersPanel({ providers }: ProvidersPanelProps) {
  const ordered = [
    ...providers.filter((p) => p.executable),
    ...providers.filter((p) => !p.executable),
  ];

  return (
    <section id="providers-panel" className="chat-scroll">
      <div className="chat-container">
        <div className="providers-head">
          <div>
            <h2>Providers</h2>
            <p className="providers-sub">See which search engines are ready to use.</p>
          </div>
        </div>

        <div id="provider-cards" className="cards">
          {ordered.map((p) => (
            <div key={p.id} className="card">
              <h3>
                <ProviderLogo id={p.id} name={p.name} src={p.logo} />
                <span>{p.name}</span>
                <span className={`badge s-${p.status}`}>{STATUS_LABEL[p.status] || p.status}</span>
              </h3>
              <p>{p.category.replaceAll("_", " ")}</p>
              <p className="about">{p.about || p.status_detail}</p>
              {p.executable && p.capabilities.length > 0 && (
                <div className="caps">
                  {p.capabilities.map((c) => (
                    <span key={c} className="badge">
                      {CAP_LABEL[c] || c}
                    </span>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
