import Link from "next/link";

const SYSTEMS = [
  ["S1", "Executive Operations"],
  ["S2", "Marketing Intelligence"],
  ["S3", "Relationship Management"],
  ["S4", "Creator Economy"],
  ["S5", "Narrative Governance"],
  ["S6", "Audience Psychology"],
  ["S7", "Behavioral Consistency"],
  ["S8", "Persuasion Governance"],
  ["S9", "Voice & Presence"],
  ["S10", "Strategic Narrative"],
];

const CAPABILITIES = [
  ["01", "Unified intelligence", "One command surface for conversations, research, memory and governed action."],
  ["02", "Open intelligence fabric", "Connect Gemini and compatible MCP services without binding the platform to one vendor."],
  ["03", "Founder-governed execution", "Identity, approvals, audit trails and controlled actions remain at the centre."],
];

export default function HomePage() {
  return (
    <main className="prime-landing min-h-screen overflow-hidden">
      <div className="prime-ambient" aria-hidden="true" />
      <header className="prime-nav">
        <Link href="/" className="prime-brand" aria-label="PAMASMMA home">
          <img src="/brand/pamasmma-symbol.svg" alt="PAMASMMA official logo" className="prime-brand-mark" />
          <span><strong>PAMASMMA</strong><small>PRIME · INTELLIGENCE, IN COMMAND</small></span>
        </Link>
        <div className="prime-nav-right">
          <span className="prime-live"><i /> PRIVATE INTELLIGENCE SYSTEM</span>
          <Link href="/auth" className="prime-nav-cta">Founder access <span>↗</span></Link>
        </div>
      </header>

      <section className="prime-hero">
        <div className="prime-hero-copy">
          <div className="prime-eyebrow"><span /> THE PERSONAL INTELLIGENCE COMMAND CENTRE</div>
          <h1>Think beyond the prompt.<br /><em>Command the whole picture.</em></h1>
          <p className="prime-lede">PAMASMMA Prime brings intelligence, memory, research and action into one governed workspace — built around your objectives, not a collection of disconnected tools.</p>
          <div className="prime-actions">
            <Link href="/auth" className="prime-button-primary">Enter PAMASMMA Prime <span>→</span></Link>
            <a href="#architecture" className="prime-button-secondary">Explore the system</a>
          </div>
          <div className="prime-proof">
            <div><b>10</b><span>cognitive systems</span></div>
            <div><b>OPEN</b><span>provider architecture</span></div>
            <div><b>GOVERNED</b><span>founder-controlled actions</span></div>
          </div>
        </div>

        <div className="prime-command-preview" aria-label="PAMASMMA Prime command centre preview">
          <div className="prime-preview-top"><div><span className="prime-preview-dot" /> PRIME COMMAND</div><span>CORE ONLINE</span></div>
          <div className="prime-preview-body">
            <aside className="prime-preview-rail">
              <img src="/brand/pamasmma-symbol.svg" alt="" />
              <span className="selected">⌘</span><span>◉</span><span>⌁</span><span>◇</span>
            </aside>
            <div className="prime-preview-main">
              <div className="prime-preview-kicker">GOOD MORNING, FOUNDER</div>
              <h2>What are we<br /><em>building today?</em></h2>
              <div className="prime-preview-search"><span>⌕</span> Ask PAMASMMA anything… <kbd>↵</kbd></div>
              <div className="prime-preview-layers">
                <div><i className="layer-gold" /><span>Reasoning</span><b>READY</b></div>
                <div><i className="layer-violet" /><span>Memory</span><b>CONNECTED</b></div>
                <div><i className="layer-teal" /><span>Web intelligence</span><b>AVAILABLE</b></div>
              </div>
              <div className="prime-preview-orbit" aria-hidden="true"><span /><span /><span /><b /></div>
            </div>
          </div>
          <div className="prime-preview-foot"><span>SECURE FOUNDER SESSION</span><span>GEMINI · MCP FABRIC · MEMORY</span></div>
        </div>
      </section>

      <section id="architecture" className="prime-capabilities">
        <div className="prime-section-heading"><div className="prime-eyebrow">A SINGLE INTELLIGENCE FABRIC</div><h2>Everything connected.<br /><em>Nothing uncontrolled.</em></h2></div>
        <div className="prime-capability-grid">
          {CAPABILITIES.map(([number, title, body]) => <article key={number} className="prime-capability"><span>{number}</span><h3>{title}</h3><p>{body}</p></article>)}
        </div>
      </section>

      <section className="prime-systems">
        <div><div className="prime-eyebrow">THE COGNITIVE ARCHITECTURE</div><h2>Ten systems.<br /><em>One coherent mind.</em></h2><p>Specialised systems work within shared context, consistent governance and a common operating loop.</p></div>
        <div className="prime-system-grid">{SYSTEMS.map(([id, name]) => <div key={id}><span>{id}</span><strong>{name}</strong></div>)}</div>
      </section>

      <footer className="prime-footer"><div className="prime-brand"><img src="/brand/pamasmma-symbol.svg" alt="" className="prime-brand-mark" /><span><strong>PAMASMMA</strong><small>PRIME · CIRVANNA</small></span></div><span>INTELLIGENCE WITH INTENT. ACTION WITH GOVERNANCE.</span></footer>
    </main>
  );
}
