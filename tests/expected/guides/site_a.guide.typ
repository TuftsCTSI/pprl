#set document(title: [Example project: guide for Ana Example], author: "pprl")
#set page(paper: "us-letter", margin: 0.75in, numbering: "1 of 1")
#set text(font: "Libertinus Serif", size: 10.5pt, lang: "en")
#set par(justify: false, spacing: 0.75em)
#set list(spacing: 0.5em)
#show raw: set text(font: "DejaVu Sans Mono")
#show heading: set block(above: 1.3em, below: 0.6em)
#show heading.where(level: 1): set text(size: 16pt)
#show heading.where(level: 2): set text(size: 11.5pt)
#show link: set text(fill: rgb("#2b5a9e"))
#set table(
  stroke: (_, y) => (bottom: 0.5pt + luma(200)),
  inset: (x: 4pt, y: 3.5pt),
  align: left + top,
)
#show table.cell.where(y: 0): strong

#let muted = rgb("#5c5c66")
// A step's box to tick and its letter, which start its heading.
#let step(body) = {
  box(width: 0.8em, height: 0.8em, stroke: 0.8pt, baseline: 0.05em)
  h(0.5em)
  text(fill: muted, weight: "regular", body)
}
// The steps of the process that a step holds, at the end of its heading.
#let pprl-step(body) = text(fill: muted, weight: "regular", body)
// Commands to type, each on a line of its own that never wraps. A command
// too wide for the line is set smaller until it fits. Raw text is set at
// 0.8em, so 11.25pt gives 9pt.
#let cmd(..commands) = layout(size => {
  let inset = 5pt
  let body = commands.pos().join("\n")
  let full = measure(text(size: 11.25pt, raw(body, block: true))).width
  let room = size.width - 2 * inset
  let fitted = if full > room { 11.25pt * (room / full) * 0.995 } else { 11.25pt }
  block(
    width: 100%,
    inset: inset,
    radius: 2pt,
    fill: luma(242),
    breakable: false,
    text(size: fitted, raw(body, block: true)),
  )
})
// A command in a sentence, which never breaks across lines.
#let ic(body) = box(text(size: 0.9em, raw(body)))
// A file or folder, and a column or value.
#let file(body) = text(size: 0.9em, raw(body))
#let code(body) = text(size: 0.9em, raw(body))
// A note the reader must not miss.
#let note(body) = block(
  breakable: false,
  stroke: (left: 3pt + rgb("#8a4b00")),
  inset: (left: 0.9em, y: 0.25em),
  body,
)
// The process diagram, drawn as SVG, as large as fits in the rest of the page.
#let diagram(svg) = block(
  height: 1fr,
  image(bytes(svg), format: "svg", width: 100%, height: 100%, fit: "contain"),
)
// The closing lines of the guide.
#let generated-by(body) = {
  v(1.5em)
  line(length: 100%, stroke: 0.5pt + luma(200))
  text(size: 0.9em, fill: muted, body)
}

= Example project: guide for Ana Example

#text(fill: muted)[pprl-kit 5.0.0.
Questions: Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).]

#line(length: 100%, stroke: 0.5pt + luma(200))

== The whole process

Each row is a step of the project. Your lane is highlighted, and the steps you take no part in are faded.

#diagram(```svg
<svg xmlns="http://www.w3.org/2000/svg" class="pprl-process" role="img" viewBox="0 0 1014 1270" width="1014" height="1270" aria-labelledby="process-title process-desc">
<title id="process-title">The steps of a project, with site_a&#x27;s steps highlighted</title>
<desc id="process-desc">1. The coordinator: pprl invite.
2. Invitation and guide, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
3. Each site participant and the link agent and the merge agent and the recipient: pprl init.
4. Public key, by encrypted email, from each site participant and the link agent and the merge agent and the recipient to the coordinator.
5. The coordinator: pprl bundles.
6. Bundle, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
7. Each site participant: Export tables.
8. Each site participant: Export identifiers.
9. Each site participant: pprl hash.
10. Hash file, through the pair&#x27;s secure channel, from each site participant to the link agent.
11. The link agent: pprl link.
12. Linkage file, through the pair&#x27;s secure channel, from the link agent to each site participant.
13. Each site participant: pprl pack.
14. Tables file, through the pair&#x27;s secure channel, from each site participant to the merge agent.
15. The merge agent: pprl merge.
16. Merge file, through the pair&#x27;s secure channel, from the merge agent to the recipient.
17. The recipient: pprl unpack.
18. The recipient: Move to approved storage.
19. Confirmation, by encrypted email, from the recipient to the coordinator.
20. Signal to wrap up, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
21. Each site participant and the link agent and the merge agent and the recipient: pprl destroy.
22. Receipt, by encrypted email, from each site participant and the link agent and the merge agent and the recipient to the coordinator.
23. The coordinator: pprl report.
24. The coordinator: pprl destroy.</desc>
<style>
.pprl-process .backdrop { fill: #ffffff; }
.pprl-process { width: 100%; height: auto; }
.pprl-process text { font: 11px system-ui, sans-serif; fill: #1d1d1f; }
.pprl-process .band.shaded { fill: #f0f0f4; }
.pprl-process .band { fill: none; }
.pprl-process .number, .pprl-process .number-heading {
  font-size: 12px; font-weight: 600; text-anchor: middle;
}
.pprl-process .sites-heading {
  font-size: 12px; font-weight: 600; text-anchor: middle;
}
.pprl-process .lane rect {
  fill: #ffffff; stroke: #1d1d1f; stroke-width: 1;
}
.pprl-process .lane text { font-size: 12px; font-weight: 600; text-anchor: middle; }
.pprl-process .lane.own rect { fill: #1d1d1f; stroke-width: 3; }
.pprl-process .lane.own text { fill: #ffffff; }
.pprl-process .lifeline { stroke: #b0b0ba; stroke-width: 1; }
.pprl-process .lifeline.own { stroke: #1d1d1f; stroke-width: 3; }
.pprl-process .pill rect { fill: #ffffff; stroke: #6e6e7a; }
.pprl-process .pill rect { stroke-width: 1.5; }
.pprl-process .pill.command rect { fill: #f6f6f9; }
.pprl-process .pill.action rect { stroke-dasharray: 4 3; }
.pprl-process .pill text, .pprl-process .label { text-anchor: middle; }
.pprl-process .email line { stroke: #2a7f62; stroke-width: 3; }
.pprl-process .email polygon { fill: #2a7f62; }
.pprl-process .channel polygon {
  fill: #1f6aa5; stroke: #ffffff; stroke-width: 1.5;
}
.pprl-process .channel text { font-size: 12px; font-weight: 700; }
.pprl-process .channel text { fill: #ffffff; }
.pprl-process .label-back { fill: #ffffff; }
.pprl-process .label-back.shaded { fill: #f0f0f4; }
.pprl-process .faded { opacity: 0.2; }
.pprl-process .item path, .pprl-process .item line { fill: none; stroke-width: 3; }
.pprl-process .item .back { stroke: #f0f0f4; stroke-width: 6; }
.pprl-process .item .edge { stroke: #ffffff; stroke-width: 7; }
.pprl-process .item circle { fill: #ffffff; stroke-width: 2.5; }
.pprl-process .item text { font-weight: 700; }
.pprl-process { max-width: 1014px; }
</style>
<rect class="backdrop" x="0" y="0" width="1014" height="1270"/>
<text class="number-heading" x="28" y="58">Step</text>
<g class="lane" data-lane="coordinator"><rect x="60" y="38" width="160" height="32" rx="4"/><text x="140" y="58">Coordinator</text></g>
<g class="lane" data-lane="link"><rect x="480" y="38" width="160" height="32" rx="4"/><text x="560" y="58">Link agent</text></g>
<g class="lane" data-lane="merge"><rect x="658" y="38" width="160" height="32" rx="4"/><text x="738" y="58">Merge agent</text></g>
<g class="lane" data-lane="recipient"><rect x="836" y="38" width="160" height="32" rx="4"/><text x="916" y="58">Recipient</text></g>
<text class="sites-heading" x="350" y="13">Site participants</text>
<g class="lane own" data-lane="site_a"><rect x="284.24" y="18" width="67.52" height="24" rx="4"/><text x="318" y="29">site_a</text></g>
<g class="lane" data-lane="site_b"><rect x="316.24" y="32" width="67.52" height="24" rx="4"/><text x="350" y="43">site_b</text></g>
<g class="lane" data-lane="site_c"><rect x="348.24" y="46" width="67.52" height="24" rx="4"/><text x="382" y="62">site_c</text></g>
<g class="bands">
<rect class="band" data-step="1" x="0" y="78" width="1014" height="48"/>
<rect class="band shaded" data-step="2" x="0" y="126" width="1014" height="48"/>
<rect class="band" data-step="3" x="0" y="174" width="1014" height="48"/>
<rect class="band shaded" data-step="4" x="0" y="222" width="1014" height="48"/>
<rect class="band" data-step="5" x="0" y="270" width="1014" height="48"/>
<rect class="band shaded" data-step="6" x="0" y="318" width="1014" height="48"/>
<rect class="band" data-step="7" x="0" y="366" width="1014" height="48"/>
<rect class="band shaded" data-step="8" x="0" y="414" width="1014" height="48"/>
<rect class="band" data-step="9" x="0" y="462" width="1014" height="48"/>
<rect class="band shaded" data-step="10" x="0" y="510" width="1014" height="48"/>
<rect class="band" data-step="11" x="0" y="558" width="1014" height="48"/>
<rect class="band shaded" data-step="12" x="0" y="606" width="1014" height="48"/>
<rect class="band" data-step="13" x="0" y="654" width="1014" height="48"/>
<rect class="band shaded" data-step="14" x="0" y="702" width="1014" height="48"/>
<rect class="band" data-step="15" x="0" y="750" width="1014" height="48"/>
<rect class="band shaded" data-step="16" x="0" y="798" width="1014" height="48"/>
<rect class="band" data-step="17" x="0" y="846" width="1014" height="48"/>
<rect class="band shaded" data-step="18" x="0" y="894" width="1014" height="48"/>
<rect class="band" data-step="19" x="0" y="942" width="1014" height="48"/>
<rect class="band shaded" data-step="20" x="0" y="990" width="1014" height="48"/>
<rect class="band" data-step="21" x="0" y="1038" width="1014" height="48"/>
<rect class="band shaded" data-step="22" x="0" y="1086" width="1014" height="48"/>
<rect class="band" data-step="23" x="0" y="1134" width="1014" height="48"/>
<rect class="band shaded" data-step="24" x="0" y="1182" width="1014" height="48"/>
</g>
<line class="lifeline" data-lane="coordinator" x1="140" y1="70" x2="140" y2="93"/>
<line class="lifeline" data-lane="coordinator" x1="140" y1="111" x2="140" y2="285"/>
<line class="lifeline" data-lane="coordinator" x1="140" y1="303" x2="140" y2="1149"/>
<line class="lifeline" data-lane="coordinator" x1="140" y1="1167" x2="140" y2="1197"/>
<line class="lifeline" data-lane="coordinator" x1="140" y1="1215" x2="140" y2="1230"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="56" x2="318" y2="132"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="162.8" x2="318" y2="189"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="207" x2="318" y2="233.2"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="264" x2="318" y2="324"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="354.8" x2="318" y2="381"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="399" x2="318" y2="429"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="447" x2="318" y2="477"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="495" x2="318" y2="669"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="687" x2="318" y2="961"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="971" x2="318" y2="996"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="1026.8" x2="318" y2="1053"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="1071" x2="318" y2="1097.2"/>
<line class="lifeline own" data-lane="site_a" x1="318" y1="1128" x2="318" y2="1230"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="70" x2="350" y2="132"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="157.6" x2="350" y2="189"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="207" x2="350" y2="238.4"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="264" x2="350" y2="324"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="349.6" x2="350" y2="381"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="399" x2="350" y2="429"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="447" x2="350" y2="477"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="495" x2="350" y2="523"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="553" x2="350" y2="619"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="649" x2="350" y2="669"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="687" x2="350" y2="715"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="745" x2="350" y2="961"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="971" x2="350" y2="996"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="1021.6" x2="350" y2="1053"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="1071" x2="350" y2="1102.4"/>
<line class="lifeline" data-lane="site_b" x1="350" y1="1128" x2="350" y2="1230"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="70" x2="382" y2="132"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="152.4" x2="382" y2="189"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="207" x2="382" y2="243.6"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="264" x2="382" y2="324"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="344.4" x2="382" y2="381"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="399" x2="382" y2="429"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="447" x2="382" y2="477"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="495" x2="382" y2="519"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="553" x2="382" y2="615"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="649" x2="382" y2="669"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="687" x2="382" y2="711"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="745" x2="382" y2="961"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="971" x2="382" y2="996"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="1016.4" x2="382" y2="1053"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="1071" x2="382" y2="1107.6"/>
<line class="lifeline" data-lane="site_c" x1="382" y1="1128" x2="382" y2="1230"/>
<line class="lifeline" data-lane="link" x1="560" y1="70" x2="560" y2="132"/>
<line class="lifeline" data-lane="link" x1="560" y1="147.2" x2="560" y2="189"/>
<line class="lifeline" data-lane="link" x1="560" y1="207" x2="560" y2="248.8"/>
<line class="lifeline" data-lane="link" x1="560" y1="264" x2="560" y2="324"/>
<line class="lifeline" data-lane="link" x1="560" y1="339.2" x2="560" y2="573"/>
<line class="lifeline" data-lane="link" x1="560" y1="591" x2="560" y2="707"/>
<line class="lifeline" data-lane="link" x1="560" y1="745" x2="560" y2="961"/>
<line class="lifeline" data-lane="link" x1="560" y1="971" x2="560" y2="996"/>
<line class="lifeline" data-lane="link" x1="560" y1="1011.2" x2="560" y2="1053"/>
<line class="lifeline" data-lane="link" x1="560" y1="1071" x2="560" y2="1112.8"/>
<line class="lifeline" data-lane="link" x1="560" y1="1128" x2="560" y2="1230"/>
<line class="lifeline" data-lane="merge" x1="738" y1="70" x2="738" y2="132"/>
<line class="lifeline" data-lane="merge" x1="738" y1="142" x2="738" y2="189"/>
<line class="lifeline" data-lane="merge" x1="738" y1="207" x2="738" y2="254"/>
<line class="lifeline" data-lane="merge" x1="738" y1="264" x2="738" y2="324"/>
<line class="lifeline" data-lane="merge" x1="738" y1="334" x2="738" y2="765"/>
<line class="lifeline" data-lane="merge" x1="738" y1="783" x2="738" y2="961"/>
<line class="lifeline" data-lane="merge" x1="738" y1="971" x2="738" y2="996"/>
<line class="lifeline" data-lane="merge" x1="738" y1="1006" x2="738" y2="1053"/>
<line class="lifeline" data-lane="merge" x1="738" y1="1071" x2="738" y2="1118"/>
<line class="lifeline" data-lane="merge" x1="738" y1="1128" x2="738" y2="1230"/>
<line class="lifeline" data-lane="recipient" x1="916" y1="70" x2="916" y2="189"/>
<line class="lifeline" data-lane="recipient" x1="916" y1="207" x2="916" y2="861"/>
<line class="lifeline" data-lane="recipient" x1="916" y1="879" x2="916" y2="909"/>
<line class="lifeline" data-lane="recipient" x1="916" y1="927" x2="916" y2="1053"/>
<line class="lifeline" data-lane="recipient" x1="916" y1="1071" x2="916" y2="1230"/>
<g class="row faded" data-step="1">
<text class="number" x="28" y="106">1</text>
<g class="pill command" data-lanes="coordinator"><rect x="95.7" y="93" width="88.6" height="18" rx="9"/><text x="140" y="106">pprl invite</text></g>
</g>
<g class="row" data-step="2">
<text class="number" x="28" y="154">2</text>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><line x1="144" y1="137" x2="902" y2="137"/><polygon points="912,137 902,134.4 902,139.6"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><line x1="144" y1="142.2" x2="724" y2="142.2"/><polygon points="734,142.2 724,139.6 724,144.8"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><line x1="144" y1="147.4" x2="546" y2="147.4"/><polygon points="556,147.4 546,144.8 546,150"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="site_c"><line x1="144" y1="152.6" x2="368" y2="152.6"/><polygon points="378,152.6 368,150 368,155.2"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="site_b"><line x1="144" y1="157.8" x2="336" y2="157.8"/><polygon points="346,157.8 336,155.2 336,160.4"/></g>
<g class="arrow email" data-from="coordinator" data-to="site_a"><line x1="144" y1="163" x2="304" y2="163"/><polygon points="314,163 304,160.4 304,165.6"/></g>
<rect class="label-back shaded" x="150" y="134" width="142" height="32"/>
<text class="label" x="221" y="154">Invitation and guide</text>
</g>
<g class="row" data-step="3">
<text class="number" x="28" y="202">3</text>
<g class="pill command" data-lanes="site_a site_b site_c"><rect x="298" y="189" width="104" height="18" rx="9"/><text x="350" y="202">pprl init</text></g>
<g class="pill command faded" data-lanes="link"><rect x="522.3" y="189" width="75.4" height="18" rx="9"/><text x="560" y="202">pprl init</text></g>
<g class="pill command faded" data-lanes="merge"><rect x="700.3" y="189" width="75.4" height="18" rx="9"/><text x="738" y="202">pprl init</text></g>
<g class="pill command faded" data-lanes="recipient"><rect x="878.3" y="189" width="75.4" height="18" rx="9"/><text x="916" y="202">pprl init</text></g>
</g>
<g class="row" data-step="4">
<text class="number" x="28" y="250">4</text>
<g class="arrow email" data-from="site_a" data-to="coordinator"><line x1="314" y1="233" x2="154" y2="233"/><polygon points="144,233 154,230.4 154,235.6"/></g>
<g class="arrow email faded" data-from="site_b" data-to="coordinator"><line x1="346" y1="238.2" x2="154" y2="238.2"/><polygon points="144,238.2 154,235.6 154,240.8"/></g>
<g class="arrow email faded" data-from="site_c" data-to="coordinator"><line x1="378" y1="243.4" x2="154" y2="243.4"/><polygon points="144,243.4 154,240.8 154,246"/></g>
<g class="arrow email faded" data-from="link" data-to="coordinator"><line x1="556" y1="248.6" x2="154" y2="248.6"/><polygon points="144,248.6 154,246 154,251.2"/></g>
<g class="arrow email faded" data-from="merge" data-to="coordinator"><line x1="734" y1="253.8" x2="154" y2="253.8"/><polygon points="144,253.8 154,251.2 154,256.4"/></g>
<g class="arrow email faded" data-from="recipient" data-to="coordinator"><line x1="912" y1="259" x2="154" y2="259"/><polygon points="144,259 154,256.4 154,261.6"/></g>
<rect class="label-back shaded" x="232" y="230" width="76" height="32"/>
<text class="label" x="270" y="250">Public key</text>
</g>
<g class="row faded" data-step="5">
<text class="number" x="28" y="298">5</text>
<g class="pill command" data-lanes="coordinator"><rect x="92.4" y="285" width="95.2" height="18" rx="9"/><text x="140" y="298">pprl bundles</text></g>
</g>
<g class="row" data-step="6">
<text class="number" x="28" y="346">6</text>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><line x1="144" y1="329" x2="902" y2="329"/><polygon points="912,329 902,326.4 902,331.6"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><line x1="144" y1="334.2" x2="724" y2="334.2"/><polygon points="734,334.2 724,331.6 724,336.8"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><line x1="144" y1="339.4" x2="546" y2="339.4"/><polygon points="556,339.4 546,336.8 546,342"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="site_c"><line x1="144" y1="344.6" x2="368" y2="344.6"/><polygon points="378,344.6 368,342 368,347.2"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="site_b"><line x1="144" y1="349.8" x2="336" y2="349.8"/><polygon points="346,349.8 336,347.2 336,352.4"/></g>
<g class="arrow email" data-from="coordinator" data-to="site_a"><line x1="144" y1="355" x2="304" y2="355"/><polygon points="314,355 304,352.4 304,357.6"/></g>
<rect class="label-back shaded" x="150" y="326" width="49.6" height="32"/>
<text class="label" x="174.8" y="346">Bundle</text>
</g>
<g class="row" data-step="7">
<text class="number" x="28" y="394">7</text>
<g class="pill action" data-lanes="site_a site_b site_c"><rect x="298" y="381" width="104" height="18" rx="9"/><text x="350" y="394">Export tables</text></g>
</g>
<g class="row" data-step="8">
<text class="number" x="28" y="442">8</text>
<g class="pill action" data-lanes="site_a site_b site_c"><rect x="282.6" y="429" width="134.8" height="18" rx="9"/><text x="350" y="442">Export identifiers</text></g>
</g>
<g class="row" data-step="9">
<text class="number" x="28" y="490">9</text>
<g class="pill command" data-lanes="site_a site_b site_c"><rect x="298" y="477" width="104" height="18" rx="9"/><text x="350" y="490">pprl hash</text></g>
</g>
<g class="row" data-step="10">
<text class="number" x="28" y="538">10</text>
<g class="arrow channel faded" data-from="site_c" data-to="link"><polygon points="390,515 539,515 539,510 552,530 539,550 539,545 390,545"/></g>
<g class="arrow channel faded" data-from="site_b" data-to="link"><polygon points="358,519 539,519 539,514 552,534 539,554 539,549 358,549"/></g>
<g class="arrow channel" data-from="site_a" data-to="link"><polygon points="326,523 539,523 539,518 552,538 539,558 539,553 326,553"/></g>
<g class="channel"><text class="label" x="464.5" y="542">Hash file</text></g>
</g>
<g class="row faded" data-step="11">
<text class="number" x="28" y="586">11</text>
<g class="pill command" data-lanes="link"><rect x="522.3" y="573" width="75.4" height="18" rx="9"/><text x="560" y="586">pprl link</text></g>
</g>
<g class="row" data-step="12">
<text class="number" x="28" y="634">12</text>
<g class="arrow channel faded" data-from="link" data-to="site_c"><polygon points="552,611 403,611 403,606 390,626 403,646 403,641 552,641"/></g>
<g class="arrow channel faded" data-from="link" data-to="site_b"><polygon points="552,615 371,615 371,610 358,630 371,650 371,645 552,645"/></g>
<g class="arrow channel" data-from="link" data-to="site_a"><polygon points="552,619 339,619 339,614 326,634 339,654 339,649 552,649"/></g>
<g class="channel"><text class="label" x="477.5" y="638">Linkage file</text></g>
</g>
<g class="row" data-step="13">
<text class="number" x="28" y="682">13</text>
<g class="pill command" data-lanes="site_a site_b site_c"><rect x="298" y="669" width="104" height="18" rx="9"/><text x="350" y="682">pprl pack</text></g>
</g>
<g class="row" data-step="14">
<text class="number" x="28" y="730">14</text>
<g class="arrow channel faded" data-from="site_c" data-to="merge"><polygon points="390,707 717,707 717,702 730,722 717,742 717,737 390,737"/></g>
<g class="arrow channel faded" data-from="site_b" data-to="merge"><polygon points="358,711 717,711 717,706 730,726 717,746 717,741 358,741"/></g>
<g class="arrow channel" data-from="site_a" data-to="merge"><polygon points="326,715 717,715 717,710 730,730 717,750 717,745 326,745"/></g>
<g class="channel"><text class="label" x="553.5" y="734">Tables file</text></g>
</g>
<g class="row faded" data-step="15">
<text class="number" x="28" y="778">15</text>
<g class="pill command" data-lanes="merge"><rect x="697" y="765" width="82" height="18" rx="9"/><text x="738" y="778">pprl merge</text></g>
</g>
<g class="row faded" data-step="16">
<text class="number" x="28" y="826">16</text>
<g class="arrow channel" data-from="merge" data-to="recipient"><polygon points="746,807 895,807 895,802 908,822 895,842 895,837 746,837"/></g>
<g class="channel"><text class="label" x="820.5" y="826">Merge file</text></g>
</g>
<g class="row faded" data-step="17">
<text class="number" x="28" y="874">17</text>
<g class="pill command" data-lanes="recipient"><rect x="871.7" y="861" width="88.6" height="18" rx="9"/><text x="916" y="874">pprl unpack</text></g>
</g>
<g class="row faded" data-step="18">
<text class="number" x="28" y="922">18</text>
<g class="pill action" data-lanes="recipient"><rect x="828.8" y="909" width="174.4" height="18" rx="9"/><text x="916" y="922">Move to approved storage</text></g>
</g>
<g class="row faded" data-step="19">
<text class="number" x="28" y="970">19</text>
<g class="arrow email" data-from="recipient" data-to="coordinator"><line x1="912" y1="966" x2="154" y2="966"/><polygon points="144,966 154,961.5 154,970.5"/></g>
<rect class="label-back" x="816.8" y="963" width="89.2" height="6"/>
<text class="label" x="861.4" y="970">Confirmation</text>
</g>
<g class="row" data-step="20">
<text class="number" x="28" y="1018">20</text>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><line x1="144" y1="1001" x2="902" y2="1001"/><polygon points="912,1001 902,998.4 902,1003.6"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><line x1="144" y1="1006.2" x2="724" y2="1006.2"/><polygon points="734,1006.2 724,1003.6 724,1008.8"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><line x1="144" y1="1011.4" x2="546" y2="1011.4"/><polygon points="556,1011.4 546,1008.8 546,1014"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="site_c"><line x1="144" y1="1016.6" x2="368" y2="1016.6"/><polygon points="378,1016.6 368,1014 368,1019.2"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="site_b"><line x1="144" y1="1021.8" x2="336" y2="1021.8"/><polygon points="346,1021.8 336,1019.2 336,1024.4"/></g>
<g class="arrow email" data-from="coordinator" data-to="site_a"><line x1="144" y1="1027" x2="304" y2="1027"/><polygon points="314,1027 304,1024.4 304,1029.6"/></g>
<rect class="label-back shaded" x="150" y="998" width="122.2" height="32"/>
<text class="label" x="211.1" y="1018">Signal to wrap up</text>
</g>
<g class="row" data-step="21">
<text class="number" x="28" y="1066">21</text>
<g class="pill command" data-lanes="site_a site_b site_c"><rect x="298" y="1053" width="104" height="18" rx="9"/><text x="350" y="1066">pprl destroy</text></g>
<g class="pill command faded" data-lanes="link"><rect x="512.4" y="1053" width="95.2" height="18" rx="9"/><text x="560" y="1066">pprl destroy</text></g>
<g class="pill command faded" data-lanes="merge"><rect x="690.4" y="1053" width="95.2" height="18" rx="9"/><text x="738" y="1066">pprl destroy</text></g>
<g class="pill command faded" data-lanes="recipient"><rect x="868.4" y="1053" width="95.2" height="18" rx="9"/><text x="916" y="1066">pprl destroy</text></g>
</g>
<g class="row" data-step="22">
<text class="number" x="28" y="1114">22</text>
<g class="arrow email" data-from="site_a" data-to="coordinator"><line x1="314" y1="1097" x2="154" y2="1097"/><polygon points="144,1097 154,1094.4 154,1099.6"/></g>
<g class="arrow email faded" data-from="site_b" data-to="coordinator"><line x1="346" y1="1102.2" x2="154" y2="1102.2"/><polygon points="144,1102.2 154,1099.6 154,1104.8"/></g>
<g class="arrow email faded" data-from="site_c" data-to="coordinator"><line x1="378" y1="1107.4" x2="154" y2="1107.4"/><polygon points="144,1107.4 154,1104.8 154,1110"/></g>
<g class="arrow email faded" data-from="link" data-to="coordinator"><line x1="556" y1="1112.6" x2="154" y2="1112.6"/><polygon points="144,1112.6 154,1110 154,1115.2"/></g>
<g class="arrow email faded" data-from="merge" data-to="coordinator"><line x1="734" y1="1117.8" x2="154" y2="1117.8"/><polygon points="144,1117.8 154,1115.2 154,1120.4"/></g>
<g class="arrow email faded" data-from="recipient" data-to="coordinator"><line x1="912" y1="1123" x2="154" y2="1123"/><polygon points="144,1123 154,1120.4 154,1125.6"/></g>
<rect class="label-back shaded" x="251.8" y="1094" width="56.2" height="32"/>
<text class="label" x="279.9" y="1114">Receipt</text>
</g>
<g class="row faded" data-step="23">
<text class="number" x="28" y="1162">23</text>
<g class="pill command" data-lanes="coordinator"><rect x="95.7" y="1149" width="88.6" height="18" rx="9"/><text x="140" y="1162">pprl report</text></g>
</g>
<g class="row faded" data-step="24">
<text class="number" x="28" y="1210">24</text>
<g class="pill command" data-lanes="coordinator"><rect x="92.4" y="1197" width="95.2" height="18" rx="9"/><text x="140" y="1210">pprl destroy</text></g>
</g>
<g class="key">
<g class="arrow channel"><polygon points="40,1245 59,1245 59,1240 72,1250 59,1260 59,1255 40,1255"/></g>
<text x="80" y="1254">Secure channel</text>
<g class="arrow email"><line x1="190" y1="1250" x2="212" y2="1250"/><polygon points="222,1250 212,1245.5 212,1254.5"/></g>
<text x="230" y="1254">Encrypted email</text>
<g class="pill command"><rect x="345" y="1243" width="28" height="14" rx="7"/></g>
<text x="381" y="1254">pprl command</text>
<g class="pill action"><rect x="485" y="1243" width="28" height="14" rx="7"/></g>
<text x="521" y="1254">Other action</text>
</g>
</svg>
```.text)

#pagebreak(weak: true)

Write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]) if anything is unclear. To troubleshoot an issue, you can send Jo Example your #file("site_a.log"); by encrypted email.

#note[
- Send files only when this guide says to, and only to the person it names.
- Save each file you receive in your workspace. However, if you receive an unexpected file, delete it and notify the coordinator.
- Don't open, rename, move or copy files in your workspace, unless this guide says to. To inspect a file, run #ic("pprl inspect") on it.
- Don't keep any files after the project ends, unless this guide says to.
]

== #step[A.] Install uv

uv is used to install Python and any required packages. Use one of the methods on the installation page, #link("https://docs.astral.sh/uv/getting-started/installation/").
If you encounter any issue, write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).

== #step[B.] Install pprl-kit 5.0.0

#cmd("uv tool install --compile-bytecode pprl-kit==5.0.0")

In a new terminal, run #ic("uv tool update-shell").

== #step[C.] Create your workspace #pprl-step[(PPRL steps 2 and 3)]

Create a new, empty folder in a location that is not covered by search indexing, cloud sync, or backups. Your hard drive must be encrypted.

Save your invitation, #file("site_a.invitation.pprl");, in the folder, open a terminal there, and run:

#cmd("pprl init")

Run every later command in this folder.

== #step[D.] Get your bundle #pprl-step[(PPRL steps 4 and 6)]

Send your public key, #file("outbox/coordinator/site_a.public_key.pprl");, to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]) by encrypted email. Save the bundle Jo Example sends back, #file("site_a.bundle.pprl");, in your workspace.

== #step[E.] Export your tables #pprl-step[(PPRL step 7)]

Prepare a script that writes a CSV for each table below to #file("tables/"); in your workspace. These files are deleted when you pack your tables (step J).

- #file("tables/scores.csv");: the columns #code("person_id"); and #code("score");; one row for each #code("person_id");. Only rows where #code("score"); is not empty are kept. #code("score"); must be a number.

Name each column exactly as above. Other columns are ignored.

Leave an unknown value empty, except in a column that identifies a row.

== #step[F.] Export your patient file #pprl-step[(PPRL step 8)]

Prepare a script that exports your patients, from the same records as your tables, to a secure place outside your workspace, then copies the export to #file("patients.csv"); in your workspace. The copy is deleted when you pack your tables (step J).

Name each column below exactly as it is here. Other columns are ignored.

#table(
  columns: 2,
  table.header([Column], [What it holds]),
  [#code("person_id");], [Your own id for the patient, written exactly as in your tables. Never empty, and on one row only.],
  [#code("name");], [As your records have it. Empty if unknown.],
  [#code("city");], [As your records have it. Empty if unknown.],
  [#code("state");], [2 capital letters, such as MA. Empty if unknown.],
  [#code("zip");], [5 digits only, with any leading zeros, such as 02111. Empty if unknown.],
  [#code("dob");], [yyyy\-mm\-dd, such as 1990\-03\-15, without a time. Empty if unknown.],
)

== #step[G.] Hash your patients #pprl-step[(PPRL step 9)]

#cmd("pprl hash")

If it reports any critical issues, fix them in your scripts, then rerun your scripts and #ic("pprl hash") until all are resolved.

If it warns of patients who can't be linked and your records have what is missing, delete #file("outbox/link/site_a.hashes.pprl");, fix your scripts, then rerun them and #ic("pprl hash").

== #step[H.] Send your hashes #pprl-step[(PPRL step 10)]

Send #file("outbox/link/site_a.hashes.pprl"); to Lee Example (#link("mailto:lee@example.org")[lee\@example.org]) over your secure channel, and keep it in #file("outbox/");. Don't run #ic("pprl hash") again.

== #step[I.] Save your linkage file #pprl-step[(PPRL step 12)]

Save the linkage file Lee Example (#link("mailto:lee@example.org")[lee\@example.org]) sends, #file("site_a.linkage.pprl");, in your workspace.

== #step[J.] Pack your tables #pprl-step[(PPRL step 13)]

#cmd("pprl pack")

== #step[K.] Send your tables #pprl-step[(PPRL step 14)]

Send #file("outbox/merge/site_a.tables.pprl"); to Max Example (#link("mailto:max@example.org")[max\@example.org]) over your secure channel.

== #step[L.] At the end of the project #pprl-step[(PPRL steps 20 to 22)]

When Jo Example says that the process is complete, delete any files you shared or received, then run:

#cmd("pprl destroy")

This deletes every file in your workspace and writes a receipt, #file("outbox/coordinator/site_a.receipt.txt");.

Send your receipt to Jo Example by encrypted email.

== #step[M.] Uninstall pprl-kit

#cmd("uv tool uninstall pprl-kit")

== #step[N.] Remove uv (optional)

Follow uv's own instructions: #link("https://docs.astral.sh/uv/getting-started/installation/#uninstallation")


#generated-by[This guide was generated at 2026\-11\-16 08:30:00 UTC\-05:00 for Example project by pprl invite, for pprl-kit 5.0.0. If anything in it does not match what pprl shows you, stop.
Write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).]
