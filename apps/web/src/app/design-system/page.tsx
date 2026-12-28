"use client";

import React, { useState } from "react";
import { Button, IconButton } from "@/components/ui/button";
import { Input, Textarea, Select } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Divider } from "@/components/ui/divider";
import { Avatar } from "@/components/ui/avatar";
import { Stack, Row } from "@/components/layout/flex";
import { Section } from "@/components/layout/section";
import { PageHeader } from "@/components/layout/page-header";
import { Drawer } from "@/components/layout/drawer";
import { Sheet } from "@/components/layout/sheet";
import { EmptyState, LoadingState, ErrorState } from "@/components/ui/state";
import { TwinCommunication } from "@/components/recruiter-ai/twin-communication";
import { Evidence } from "@/components/recruiter-ai/evidence";
import { Timeline, TimelineItem } from "@/components/recruiter-ai/timeline";
import { Attention } from "@/components/recruiter-ai/attention";
import { BrandLockup, BrandMark } from "@/components/brand-mark";
import { COLOURS, DECORATIVE, PAIRS, contrast, type ColourName } from "./tokens";
import { TwinGlyph } from "@/components/twin-glyph";
import { TwinWorkingLine } from "@/components/twin-working-line";
import { Sparkles } from "lucide-react";
import { BrandLabel, BrandLogo } from "@/components/ui/brand-logo";
import { BRANDS, BRAND_IDS, type BrandEntry, type BrandGround } from "@/lib/brands";

/** Twin Light (D59), set out: the gradient and the three components that may use it. */
function TwinLight() {
  const [working, setWorking] = useState(true);
  return (
    <Section>
      <h3>Twin Light</h3>
      <Divider className="mb-16" />
      <p style={{ color: "var(--color-text-secondary)", marginBottom: 16 }}>
        One gradient, <code className="count">#1D4ED8 → #0891B2 → #5EEAD4</code>, at 120° on shapes and left to right on lines.
        It marks the Twin in three places only: the mark and its glyph, the ring on Ask your Twin, and the working line while the Twin really works.
        Never on text, never a button&apos;s fill, never a judgment.
      </p>
      <div aria-hidden="true" style={{ height: 48, borderRadius: 12, background: "var(--twin-light)", marginBottom: 16 }} />
      <ol style={{ display: "grid", gap: 16, paddingLeft: 20, margin: 0 }}>
        <li>
          <strong>The mark and the glyph.</strong>
          <Row gap={16} style={{ alignItems: "center", marginTop: 8 }}>
            <BrandMark size={40} />
            <span className="twin-did"><TwinGlyph size={16} /><span>I read 6 resumes. 2 meet every must-have.</span></span>
          </Row>
        </li>
        <li>
          <strong>Ask your Twin:</strong> an ink button inside a 2px ring.
          <div style={{ marginTop: 8, position: "relative", height: 48 }}>
            <button type="button" className="twin-ai-fab twin-ask" style={{ position: "static" }}>
              <span className="twin-ai-fab-sparkle" aria-hidden="true"><Sparkles size={16} /></span>
              <span className="twin-ai-fab-label">Ask your Twin</span>
            </button>
          </div>
        </li>
        <li>
          <strong>The working line:</strong> 3px, sweeping only while the Twin works; still under reduced motion.
          <div style={{ marginTop: 8, display: "flex", alignItems: "center", gap: 12 }}>
            <div style={{ width: 320, minHeight: 3 }}><TwinWorkingLine working={working} /></div>
            <Button variant="ghost" onClick={() => setWorking((w) => !w)}>{working ? "Stop the sample" : "Start the sample"}</Button>
          </div>
        </li>
      </ol>
      <table className="ds-contrast" style={{ width: "100%", borderCollapse: "collapse", fontSize: "var(--text-sm)", marginTop: 24 }}>
        <caption style={{ textAlign: "left", marginBottom: 8, fontWeight: 600 }}>Twin Light&apos;s stops, for the record (decorative: the words and the ink carry the meaning)</caption>
        <thead>
          <tr>
            <th scope="col" style={{ textAlign: "left" }}>Stop on background</th>
            <th scope="col" style={{ textAlign: "left" }}>Where</th>
            <th scope="col" style={{ textAlign: "right" }}>Ratio</th>
          </tr>
        </thead>
        <tbody>
          {DECORATIVE.map((d) => (
            <tr key={`${d.fg}-${d.bg}`} style={{ borderTop: "1px solid var(--color-border-subtle)" }}>
              <td style={{ padding: "6px 0" }}>{d.fg} on {d.bg}</td>
              <td>{d.use}</td>
              <td className="count" style={{ textAlign: "right" }}>{contrast(COLOURS[d.fg], COLOURS[d.bg]).toFixed(2)}:1</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  );
}

/** External products' logos (D60, proposed): every brand at every size, on light and dark ground. */
function BrandLogos() {
  const sizes = [16, 20, 24, 32] as const;
  const grounds: { ground: BrandGround; bg: string; fg: string }[] = [
    { ground: "light", bg: "var(--color-surface)", fg: "var(--color-text-primary)" },
    { ground: "dark", bg: "#16171a", fg: "#f4f3ef" },
  ];
  return (
    <Section>
      <h3>Other products&apos; logos</h3>
      <Divider className="mb-16" />
      <p style={{ color: "var(--color-text-secondary)", marginBottom: 16 }}>
        Each product&apos;s own file, untouched, beside its name and never instead of it. A product whose owner has not allowed this use
        shows its name as text only, with no mark, until they do. The record is <code>docs/BRAND_ASSETS.md</code>.
      </p>
      <table className="ds-contrast" style={{ width: "100%", borderCollapse: "collapse", fontSize: "var(--text-sm)" }}>
        <caption style={{ textAlign: "left", marginBottom: 8, fontWeight: 600 }}>Every brand at 16, 20, 24 and 32px</caption>
        <thead>
          <tr>
            <th scope="col" style={{ textAlign: "left" }}>Brand</th>
            {grounds.map((g) => (
              <th key={g.ground} scope="col" style={{ textAlign: "left" }}>On {g.ground}</th>
            ))}
            <th scope="col" style={{ textAlign: "left" }}>Status</th>
          </tr>
        </thead>
        <tbody>
          {BRAND_IDS.map((id) => {
            const b: BrandEntry = BRANDS[id];
            return (
              <tr key={id} style={{ borderTop: "1px solid var(--color-border-subtle)", verticalAlign: "middle" }}>
                <td style={{ padding: "10px 8px 10px 0" }}>
                  <BrandLabel brand={id} />
                  <br />
                  <code className="count" style={{ color: "var(--color-text-secondary)" }}>{id}</code>
                </td>
                {grounds.map((g) => (
                  <td key={g.ground} style={{ padding: "10px 8px 10px 0" }}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 14, padding: "10px 14px", borderRadius: 8, background: g.bg, color: g.fg, border: "1px solid var(--color-border)" }}>
                      {sizes.map((size) => (
                        <BrandLogo key={size} brand={id} size={size} ground={g.ground} title={`${b.name}, ${size}px, on ${g.ground}`} />
                      ))}
                    </span>
                  </td>
                ))}
                <td style={{ padding: "10px 0", maxWidth: 320 }}>
                  {b.status === "approved" ? (
                    <Badge variant="success">Official file</Badge>
                  ) : (
                    <>
                      <Badge variant="warning">Pending asset</Badge>
                      <span style={{ display: "block", marginTop: 4, color: "var(--color-text-secondary)" }}>{b.pendingReason}</span>
                    </>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </Section>
  );
}

/** The identity, set out: every colour, and every pair in use with its measured contrast (D47). */
function Identity() {
  const names = Object.keys(COLOURS) as ColourName[];
  return (
    <Section>
      <h3>Ink palette</h3>
      <Divider className="mb-16" />
      <Row gap={16} style={{ alignItems: "center", marginBottom: 16, flexWrap: "wrap" }}>
        <BrandMark size={40} />
        <BrandLockup />
      </Row>
      <p style={{ color: "var(--color-text-secondary)", marginBottom: 16 }}>
        Every word is ink or secondary ink. The Twin is marked by Twin Light, below, in three places only. The recruiter&apos;s own actions are ink. Amber means &ldquo;needs you&rdquo;, nothing else.
      </p>
      <ul aria-label="Colours" style={{ listStyle: "none", padding: 0, margin: "0 0 24px", display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: 12 }}>
        {names.map((n) => (
          <li key={n} style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span aria-hidden="true" style={{ width: 28, height: 28, borderRadius: 6, border: "1px solid var(--color-border)", background: COLOURS[n] }} />
            <span style={{ fontSize: "var(--text-sm)" }}>
              {n}<br /><code className="count" style={{ color: "var(--color-text-secondary)" }}>{COLOURS[n]}</code>
            </span>
          </li>
        ))}
      </ul>
      <table className="ds-contrast" style={{ width: "100%", borderCollapse: "collapse", fontSize: "var(--text-sm)" }}>
        <caption style={{ textAlign: "left", marginBottom: 8, fontWeight: 600 }}>Every colour pair in use, measured (WCAG AA)</caption>
        <thead>
          <tr>
            <th scope="col" style={{ textAlign: "left" }}>Sample</th>
            <th scope="col" style={{ textAlign: "left" }}>Foreground on background</th>
            <th scope="col" style={{ textAlign: "left" }}>Where</th>
            <th scope="col" style={{ textAlign: "right" }}>Ratio</th>
            <th scope="col" style={{ textAlign: "right" }}>Needs</th>
          </tr>
        </thead>
        <tbody>
          {PAIRS.map((p) => {
            const r = contrast(COLOURS[p.fg], COLOURS[p.bg]);
            return (
              <tr key={`${p.fg}-${p.bg}-${p.use}`} style={{ borderTop: "1px solid var(--color-border-subtle)" }}>
                <td style={{ padding: "6px 0" }}>
                  {p.min === 3 ? (
                    // A graphic is judged at 3:1, so its sample is a shape, not text (text is judged at 4.5:1).
                    <span aria-hidden="true" style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", width: 34, height: 24, borderRadius: 4, background: COLOURS[p.bg], border: "1px solid var(--color-border)" }}>
                      <span style={{ width: 12, height: 12, borderRadius: 3, background: COLOURS[p.fg] }} />
                    </span>
                  ) : (
                    <span style={{ display: "inline-block", padding: "2px 8px", borderRadius: 4, background: COLOURS[p.bg], color: COLOURS[p.fg], border: "1px solid var(--color-border)" }}>Aa</span>
                  )}
                </td>
                <td>{p.fg} on {p.bg}</td>
                <td>{p.use}</td>
                <td className="count" style={{ textAlign: "right" }}>{r.toFixed(2)}:1</td>
                <td className="count" style={{ textAlign: "right" }}>{r >= p.min ? `≥ ${p.min} ✓` : `≥ ${p.min} ✗`}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </Section>
  );
}

export default function DesignSystemPage() {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);

  return (
    <div style={{ maxWidth: 1000, margin: "0 auto", padding: "var(--space-6) var(--space-4)" }}>
      <PageHeader 
        title="Recruiter AI design system"
        subtitle="Ink palette: the tokens, the colour rule, and every pair measured"
        actions={
          <Row gap={8} style={{ flexWrap: "wrap" }}>
            <Button variant="ghost">Secondary</Button>
            <Button>Primary</Button>
          </Row>
        }
      />

      <Identity />
      <TwinLight />
      <BrandLogos />

      <Section>
        <h3>Typography</h3>
        <Divider className="mb-16" />
        <Stack gap={8}>
          <h1>Display heading (h1)</h1>
          <h2>Page title (h2)</h2>
          <h3>Section title (h3)</h3>
          <p>Body text. The quick brown fox jumps over the lazy dog. <strong>Bold text</strong> and <em>italic text</em>.</p>
          <p style={{ color: "var(--color-text-secondary)" }}>Secondary text. Used for less important information.</p>
          <p style={{ color: "var(--color-text-tertiary)", fontSize: "0.85rem" }}>Metadata text. Very small.</p>
        </Stack>
      </Section>

      <Section>
        <h3>Buttons & Inputs</h3>
        <Divider className="mb-16" />
        <Stack gap={16}>
          <Row gap={16} style={{ flexWrap: "wrap" }}>
            <Button>Primary button</Button>
            <Button variant="ghost">Ghost button</Button>
            <Button variant="danger">Danger button</Button>
            <Button size="small">Small</Button>
            <Button disabled>Disabled</Button>
            <IconButton aria-label="Settings">⚙️</IconButton>
          </Row>
          <Row gap={16} style={{ flexWrap: "wrap" }}>
            <Input placeholder="Placeholder text" aria-label="Example text field" style={{ maxWidth: 300 }} />
            <Select aria-label="Example choice" style={{ maxWidth: 200 }}>
              <option>Option 1</option>
              <option>Option 2</option>
            </Select>
          </Row>
          <Textarea placeholder="Textarea" style={{ maxWidth: 500 }} />
        </Stack>
      </Section>

      <Section>
        <h3>Badges & Avatars</h3>
        <Divider className="mb-16" />
        <Row gap={16} style={{ flexWrap: "wrap" }}>
          <Badge>Default</Badge>
          <Badge variant="success">Success</Badge>
          <Badge variant="warning">Warning</Badge>
          <Badge variant="danger">Danger</Badge>
          <Badge variant="info">Info</Badge>
        </Row>
        <Row gap={16} style={{ marginTop: 16 }}>
          <Avatar fallback="AB" size="small" />
          <Avatar fallback="CD" />
          <Avatar fallback="EF" size="large" />
        </Row>
      </Section>

      <Section>
        <h3>Recruiter AI primitives</h3>
        <Divider className="mb-16" />
        <Stack gap={32}>
          <div>
            <h4>Twin communication</h4>
            <TwinCommunication 
              message="I found 3 candidates worth reviewing. One more candidate needs verification."
              action={<Button size="small">Review candidates</Button>}
            />
          </div>

          <div>
            <h4>Evidence block</h4>
            <Evidence 
              title="Production ownership"
              judgment="Supported"
              summary="The candidate describes leading production deployment and owning the service after launch."
              quote="I was the primary owner of the billing service, leading its deployment to production and maintaining an on-call rotation for it."
              source="Resume · Work experience"
            />
            <div style={{ marginTop: 16 }} />
            <Evidence 
              title="Distributed Systems"
              judgment="Unknown"
              summary="There is no clear mention of distributed systems experience in the provided materials."
            />
          </div>

          <div>
            <h4>Timeline</h4>
            <Timeline>
              <TimelineItem title="Reviewed resume" description="Extracted core skills and experience." />
              <TimelineItem title="Verified backend ownership" description="Found evidence in the previous role." />
              <TimelineItem title="Candidate responded" description="Clarified questions about production scale." />
            </Timeline>
          </div>

          <div>
            <h4>Attention (Needs You)</h4>
            <Attention 
              message="I found a promising candidate, but ownership of production systems is still unclear."
              reason="This requirement is important for the role."
              action={<Button size="small">Review candidate</Button>}
            />
          </div>
        </Stack>
      </Section>

      <Section>
        <h3>States</h3>
        <Divider className="mb-16" />
        <Row gap={16} align="flex-start">
          <div style={{ flex: "1 1 240px", minWidth: 0, border: "1px solid var(--color-border-subtle)", borderRadius: 8 }}>
            <EmptyState 
              icon="📄" 
              title="No candidates yet" 
              description="Your Twin is still reviewing the talent pool." 
            />
          </div>
          <div style={{ flex: "1 1 240px", minWidth: 0, border: "1px solid var(--color-border-subtle)", borderRadius: 8 }}>
            <LoadingState text="Your Twin is reviewing candidates…" />
          </div>
          <div style={{ flex: "1 1 240px", minWidth: 0, border: "1px solid var(--color-border-subtle)", borderRadius: 8 }}>
            <ErrorState />
          </div>
        </Row>
      </Section>

      <Section>
        <h3>Responsive primitives</h3>
        <Divider className="mb-16" />
        <Row gap={16} style={{ flexWrap: "wrap" }}>
          <Button onClick={() => setDrawerOpen(true)}>Open drawer</Button>
          <Button onClick={() => setSheetOpen(true)}>Open sheet</Button>
        </Row>
      </Section>

      <Drawer isOpen={drawerOpen} onClose={() => setDrawerOpen(false)} title="Drawer Context">
        <p>This is a contextual side panel typically used on desktop.</p>
        <Stack gap={16} style={{ marginTop: 32 }}>
          <Button onClick={() => setDrawerOpen(false)} fullWidth>Close drawer</Button>
        </Stack>
      </Drawer>

      <Sheet isOpen={sheetOpen} onClose={() => setSheetOpen(false)} title="Mobile Sheet">
        <p>This is a bottom sheet typically used on mobile screens.</p>
        <Stack gap={16} style={{ marginTop: 32 }}>
          <Button onClick={() => setSheetOpen(false)} fullWidth>Close sheet</Button>
        </Stack>
      </Sheet>

    </div>
  );
}
