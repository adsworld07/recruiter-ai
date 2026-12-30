"use client";

import { useState, type ReactNode } from "react";
import { Plus } from "lucide-react";
import { BrandLockup, BrandMark } from "@/components/brand-mark";
import { AssistantGlyph } from "@/components/assistant-glyph";
import { AssistantWorkingLine } from "@/components/assistant-working-line";
import { Cited } from "@/components/cited";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Select, Textarea } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state";
import { BrandLabel, BrandLogo } from "@/components/ui/brand-logo";
import { BRANDS, BRAND_IDS, type BrandEntry } from "@/lib/brands";
import { COLOURS, PAIRS, contrast, type ColourName } from "./tokens";

function Part({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="section">
      <h2 className="block-title">{title}</h2>
      {note && <p style={{ maxWidth: "68ch", margin: "4px 0 0", color: "var(--text-2)" }}>{note}</p>}
      <div style={{ marginTop: 14 }}>{children}</div>
    </section>
  );
}

const row = { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 14 } as const;

function Colours() {
  const names = Object.keys(COLOURS) as ColourName[];
  return (
    <Part title="Colour" note="Evergreen is what you can do and what is shown to be true. Clay means this waits on you. The marker sits behind a person's own words, quoted as evidence, and nowhere else.">
      <ul aria-label="Colours" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(170px, 1fr))", gap: 12, listStyle: "none" }}>
        {names.map((n) => (
          <li key={n} style={{ display: "flex", alignItems: "center", gap: 10, fontSize: "var(--size-sm)" }}>
            <span aria-hidden="true" style={{ width: 34, height: 34, border: "1px solid var(--rule)", borderRadius: "var(--round)", background: COLOURS[n] }} />
            <span>{n}<br /><code className="count" style={{ color: "var(--text-2)" }}>{COLOURS[n]}</code></span>
          </li>
        ))}
      </ul>
    </Part>
  );
}

function Contrast() {
  return (
    <Part title="Contrast" note="Every pair in use, measured. Text needs 4.5:1 and graphics 3:1 (WCAG AA); a test fails the build if one drops below.">
      <div className="list-card" style={{ overflowX: "auto" }}>
        <table className="roles-table">
          <thead>
            <tr><th scope="col">Sample</th><th scope="col">Pair</th><th scope="col">Where</th><th scope="col">Ratio</th></tr>
          </thead>
          <tbody>
            {PAIRS.map((p) => (
              <tr key={`${p.fg}-${p.bg}-${p.use}`} style={{ cursor: "default" }}>
                <td>
                  <span aria-hidden={p.min === 3 || undefined} style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", width: 40, height: 26, border: "1px solid var(--rule)", borderRadius: "var(--round-s)", background: COLOURS[p.bg], color: COLOURS[p.fg] }}>
                    {p.min === 3 ? <span style={{ width: 12, height: 12, borderRadius: 2, background: COLOURS[p.fg] }} /> : "Aa"}
                  </span>
                </td>
                <td>{p.fg} on {p.bg}</td>
                <td>{p.use}</td>
                <td className="count">{contrast(COLOURS[p.fg], COLOURS[p.bg]).toFixed(1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Part>
  );
}

function OtherLogos() {
  return (
    <Part title="Other products' logos" note="Each product's own file, untouched, beside its name and never instead of it. A product whose owner has not allowed this shows its name only. The record is docs/BRAND_ASSETS.md.">
      <ul className="list-card" style={{ listStyle: "none" }}>
        {BRAND_IDS.map((id) => {
          const b: BrandEntry = BRANDS[id];
          return (
            <li key={id} className="list-row" style={{ cursor: "default" }}>
              <span className="list-row-main"><BrandLabel brand={id} /></span>
              <span style={{ ...row, gap: 12 }}>
                {([16, 24, 32] as const).map((size) => <BrandLogo key={size} brand={id} size={size} ground="light" title={`${b.name}, ${size}px`} />)}
              </span>
              <span style={{ width: 280 }}>
                <Badge variant={b.status === "approved" ? "success" : "warning"}>{b.status === "approved" ? "Official file" : "Name only"}</Badge>
              </span>
            </li>
          );
        })}
      </ul>
    </Part>
  );
}

export default function DesignSystemPage() {
  const [dialog, setDialog] = useState(false);
  const [working, setWorking] = useState(true);
  return (
    <div className="main">
      <div className="page">
        <header className="page-header">
          <div>
            <div style={{ marginBottom: 14 }}><BrandLockup /></div>
            <h1>Design system</h1>
            <p className="page-subtitle">Every claim cites its source. The interface stays quiet so a quoted line can be the brightest thing on the page.</p>
          </div>
        </header>

        <Part title="The mark" note="Two brackets around a line of evidence, the way an editor marks a quoted source.">
          <div className="card" style={{ ...row, gap: 32 }}>
            {[64, 40, 24, 16].map((s) => <BrandMark key={s} size={s} />)}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/recruiter-ai-mark.svg" width={64} height={64} alt="The tile version of the mark" />
          </div>
        </Part>

        <Colours />

        <Part title="Type" note="Schibsted Grotesk for headings, IBM Plex Sans for everything you read, IBM Plex Mono for counts and shortcuts.">
          <div className="card" style={{ display: "grid", gap: 12 }}>
            <p className="title-page">Senior platform engineer</p>
            <p className="block-title">What needs you</p>
            <p style={{ fontSize: 16, lineHeight: "25px" }}>Shows three of the four must-haves. The resume does not say whether they have led an on-call rota.</p>
            <p>Body text for lists, forms and tables.</p>
            <p style={{ color: "var(--text-3)", fontSize: "var(--size-sm)" }}>Meta text: dates, sources and counts such as <span className="count">12</span></p>
          </div>
        </Part>

        <Part title="Evidence" note="The claim and where it stands on the left; its source on the right.">
          <div className="evidence-group">
            <h3>Must-haves</h3>
            {([["Runs production Postgres", "shown", "Shown", "Moved a 4 TB Postgres cluster to a new region with no downtime."],
              ["Led an on-call rota", "partly", "Partly shown", "Joined the platform on-call rota in 2023."],
              ["Right to work in the UK", "open", "Not settled yet", null]] as const).map(([name, verdict, label, quote]) => (
              <div key={name} className="cw-req-row">
                <div className="cw-req-claim"><span className="cw-req-name">{name}</span><span className={`verdict verdict--${verdict}`}>{label}</span></div>
                <div>
                  <div className="evidence-source">From the resume</div>
                  {quote ? <Cited>{quote}</Cited> : <div className="evidence-none">Nothing on the resume settles this.</div>}
                </div>
              </div>
            ))}
          </div>
        </Part>

        <Part title="Controls">
          <div className="card" style={{ display: "grid", gap: 18 }}>
            <div style={row}>
              <Button><Plus size={15} aria-hidden="true" /> Primary</Button>
              <Button variant="ghost">Secondary</Button>
              <Button variant="danger">Destructive</Button>
              <Button size="small">Small</Button>
              <Button disabled>Disabled</Button>
              <button type="button" className="text-link" style={{ border: 0, background: "none", cursor: "pointer" }} onClick={() => setDialog(true)}>Open a dialog</button>
            </div>
            <div style={row}>
              <Input placeholder="Placeholder text" aria-label="Example text field" style={{ maxWidth: 260 }} />
              <Select aria-label="Example choice" style={{ maxWidth: 180 }}><option>Option one</option><option>Option two</option></Select>
              <label style={{ ...row, gap: 8 }}><input type="checkbox" defaultChecked /> Checked</label>
              <label style={{ ...row, gap: 8 }}><input type="checkbox" /> Not checked</label>
            </div>
            <Textarea placeholder="Longer text" aria-label="Example longer text" style={{ maxWidth: 460 }} />
          </div>
        </Part>

        <Part title="Status" note="A small square and a word. How much of the square is filled says it without colour. Only Needs you is a filled shape.">
          <div className="card" style={{ ...row, gap: 24 }}>
            <Badge variant="success">Strong match</Badge>
            <Badge variant="info">Possible match</Badge>
            <Badge>Not a match</Badge>
            <Badge variant="warning">Couldn&apos;t read</Badge>
            <Badge variant="danger">Failed</Badge>
            <span className="needs-marker">Needs you</span>
            <span className="status-pill live">Live</span>
          </div>
        </Part>

        <Part title="The assistant" note="A small tag before a line it wrote, and a thin line that moves only while it is really working.">
          <div className="card" style={{ display: "grid", gap: 16 }}>
            <p className="assistant-did"><AssistantGlyph /><span>I read 6 resumes. 2 meet every must-have.</span></p>
            <div style={row}>
              <div style={{ width: 320, minHeight: 2 }}><AssistantWorkingLine working={working} /></div>
              <Button variant="ghost" size="small" onClick={() => setWorking((w) => !w)}>{working ? "Stop the sample" : "Start the sample"}</Button>
            </div>
          </div>
        </Part>

        <Part title="States">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 16 }}>
            <div className="list-card"><EmptyState title="No candidates yet" description="Add resumes, or share the job link." /></div>
            <div className="list-card"><LoadingState text="Reading candidates…" /></div>
            <div className="list-card"><ErrorState /></div>
          </div>
          <div className="alert alert-success" style={{ marginTop: 16 }}>Saved. Nothing was sent to the candidate.</div>
          <div className="alert alert-error">The file could not be read. Try a PDF or a Word document.</div>
        </Part>

        <Contrast />
        <OtherLogos />
      </div>
      {dialog && (
        <Modal title="A dialog" onClose={() => setDialog(false)}>
          <p style={{ marginBottom: 16 }}>Escape closes it, and focus goes back to where it was.</p>
          <Button onClick={() => setDialog(false)}>Done</Button>
        </Modal>
      )}
    </div>
  );
}
