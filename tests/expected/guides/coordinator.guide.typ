#set document(title: [Example project: guide for the coordinator], author: "pprl")
#set page(paper: "us-letter", margin: 0.75in, numbering: "1 of 1")
#set text(font: "Libertinus Serif", size: 11pt, lang: "en")
#set par(justify: false)
#show raw: set text(font: "DejaVu Sans Mono")
#show heading: set block(above: 1.6em, below: 0.8em)
#show heading.where(level: 1): set text(size: 18pt)
#show link: set text(fill: rgb("#2b5a9e"))
#set table(
  stroke: (_, y) => (bottom: 0.5pt + luma(200)),
  inset: (x: 4pt, y: 5pt),
  align: left + top,
)
#show table.cell.where(y: 0): strong

#let muted = rgb("#5c5c66")
// A step's letter, and the steps of the process it holds, in its heading.
#let step(body) = text(fill: muted, weight: "regular", body)
#let pprl-step(body) = text(fill: muted, weight: "regular", body)
// Commands to type, each on a line of its own that never wraps. A command
// too wide for the line is set smaller until it fits. Raw text is set at
// 0.8em, so 11.25pt gives 9pt.
#let cmd(..commands) = layout(size => {
  let inset = 6pt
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
  stroke: (left: 3pt + rgb("#8a4b00")),
  inset: (left: 0.9em, y: 0.25em),
  body,
)
// The process diagram, drawn as SVG.
#let diagram(svg) = image(bytes(svg), format: "svg", width: 100%)
// The closing lines of the guide.
#let generated-by(body) = {
  v(2em)
  line(length: 100%, stroke: 0.5pt + luma(200))
  text(size: 0.9em, fill: muted, body)
}

= Example project: guide for the coordinator

#text(fill: muted)[pprl 3.0.0, generated at 2026\-11\-16 08:30:00. Questions: Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).]

#line(length: 100%, stroke: 0.5pt + luma(200))

You are *the coordinator* of Example project: you choose its settings, and write and send every role's bundle and guide. This guide stays in your workspace, and is never sent.

#note[Each role is held by a different person: the site participants, the link agent, the merge agent and the recipient. The link agent sees the sites' hashes, and the merge agent their tables: neither holds the project's secret.]

The project's times:

#table(
  columns: 2,
  table.header([Planned], [What happens]),
  [09:00 on Monday 16 November 2026], [Send bundles and guides (step E)],
  [09:30 on Monday 16 November 2026], [Receive public keys, and send secret files and key files (step F)],
  [12:00 on Monday 16 November 2026], [Each site sends hashes to link agent],
  [14:00 on Monday 16 November 2026], [Link agent sends linkage file to each site],
  [15:00 on Monday 16 November 2026], [Each site sends tables to merge agent],
  [16:30 on Monday 16 November 2026], [Merge agent sends merged dataset to recipient],
  [16:45 on Monday 16 November 2026], [Recipient tells you that the merged dataset is stored],
  [17:00 on Monday 16 November 2026], [Every role destroys workspace and sends receipt to you (step G)],
)

All times are Eastern time.

== Who sends what

Before the first step, each pair\'s channel is set up and tested.

#diagram(```svg
<svg xmlns="http://www.w3.org/2000/svg" class="pprl-process" role="img" viewBox="0 0 950 950" width="950" height="950" aria-labelledby="process-title process-desc">
<title id="process-title">The steps of a project, with the coordinator&#x27;s steps highlighted</title>
<desc id="process-desc">1. The coordinator: pprl init.
2. The coordinator: pprl bundles.
3. The coordinator: pprl guides.
4. Bundle and guide, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
5. Each site participant and the link agent and the merge agent and the recipient: pprl init.
6. Public key, by encrypted email, from each site participant and the link agent and the merge agent and the recipient to the coordinator.
7. The coordinator: pprl secrets.
8. Secret file, by encrypted email, from the coordinator to each site participant.
9. Key file, by encrypted email, from the coordinator to the merge agent and the recipient.
10. Each site participant: Export tables.
11. Each site participant: pprl select.
12. Each site participant: Export identifiers.
13. Each site participant: pprl clean.
14. Each site participant: pprl hash.
15. Hashes, through the pair&#x27;s secure channel, from each site participant to the link agent.
16. The link agent: pprl link.
17. Linkage file, through the pair&#x27;s secure channel, from the link agent to each site participant.
18. Each site participant: pprl pack.
19. Tables, through the pair&#x27;s secure channel, from each site participant to the merge agent.
20. The merge agent: pprl merge.
21. Merged dataset, through the pair&#x27;s secure channel, from the merge agent to the recipient.
22. The recipient: pprl unpack.
23. The recipient: Move to approved storage.
24. Confirmation, by encrypted email, from the recipient to the coordinator.
25. Signal to wrap up, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
26. Each site participant and the link agent and the merge agent and the recipient: pprl destroy.
27. Receipt, by encrypted email, from each site participant and the link agent and the merge agent and the recipient to the coordinator.
28. The coordinator: Read linkage summary.
29. The coordinator: pprl destroy.</desc>
<style>
.pprl-process .backdrop { fill: #ffffff; }
.pprl-process { width: 100%; height: auto; max-width: 950px; }
.pprl-process text { font: 11px system-ui, sans-serif; fill: #1d1d1f; }
.pprl-process .band.shaded { fill: #f0f0f4; }
.pprl-process .band { fill: none; }
.pprl-process .number, .pprl-process .number-heading {
  font-size: 12px; font-weight: 600; text-anchor: middle;
}
.pprl-process .lane rect { fill: none; stroke: #1d1d1f; stroke-width: 1; }
.pprl-process .lane text { font-size: 12px; font-weight: 600; text-anchor: middle; }
.pprl-process .lane.own rect { fill: #2b5a9e; stroke-width: 3; }
.pprl-process .lane.own text { fill: #ffffff; }
.pprl-process .lifeline { stroke: #5c5c66; stroke-width: 1; }
.pprl-process .lifeline.own { stroke: #1d1d1f; stroke-width: 3; }
.pprl-process .pill rect { fill: #ffffff; stroke: #7a3d99; }
.pprl-process .pill rect { stroke-width: 1.5; }
.pprl-process .pill.command rect { fill: #f3e9f8; stroke-dasharray: 4 3; }
.pprl-process .pill text, .pprl-process .label { text-anchor: middle; }
.pprl-process .arrow line, .pprl-process .arrow path { stroke: #1f6aa5; }
.pprl-process .arrow path { fill: none; }
.pprl-process .arrow polygon { fill: #1f6aa5; }
.pprl-process .email line, .pprl-process .email path { stroke: #2a7f62; }
.pprl-process .email polygon { fill: #2a7f62; }
.pprl-process .faded { opacity: 0.2; }
</style>
<rect class="backdrop" x="0" y="0" width="950" height="950"/>
<text class="number-heading" x="28" y="22">Step</text>
<g class="lane own" data-role="coordinator"><rect x="60" y="2" width="160" height="32" rx="4"/><text x="140" y="22">Coordinator</text></g>
<g class="lane" data-role="site"><rect x="238" y="2" width="160" height="32" rx="4"/><text x="318" y="22">Site participant</text></g>
<g class="lane" data-role="link"><rect x="416" y="2" width="160" height="32" rx="4"/><text x="496" y="22">Link agent</text></g>
<g class="lane" data-role="merge"><rect x="594" y="2" width="160" height="32" rx="4"/><text x="674" y="22">Merge agent</text></g>
<g class="lane" data-role="recipient"><rect x="772" y="2" width="160" height="32" rx="4"/><text x="852" y="22">Recipient</text></g>
<g class="bands">
<rect class="band" data-step="1" x="0" y="42" width="950" height="30"/>
<rect class="band shaded" data-step="2" x="0" y="72" width="950" height="30"/>
<rect class="band" data-step="3" x="0" y="102" width="950" height="30"/>
<rect class="band shaded" data-step="4" x="0" y="132" width="950" height="30"/>
<rect class="band" data-step="5" x="0" y="162" width="950" height="30"/>
<rect class="band shaded" data-step="6" x="0" y="192" width="950" height="30"/>
<rect class="band" data-step="7" x="0" y="222" width="950" height="30"/>
<rect class="band shaded" data-step="8" x="0" y="252" width="950" height="30"/>
<rect class="band" data-step="9" x="0" y="282" width="950" height="30"/>
<rect class="band shaded" data-step="10" x="0" y="312" width="950" height="30"/>
<rect class="band" data-step="11" x="0" y="342" width="950" height="30"/>
<rect class="band shaded" data-step="12" x="0" y="372" width="950" height="30"/>
<rect class="band" data-step="13" x="0" y="402" width="950" height="30"/>
<rect class="band shaded" data-step="14" x="0" y="432" width="950" height="30"/>
<rect class="band" data-step="15" x="0" y="462" width="950" height="30"/>
<rect class="band shaded" data-step="16" x="0" y="492" width="950" height="30"/>
<rect class="band" data-step="17" x="0" y="522" width="950" height="30"/>
<rect class="band shaded" data-step="18" x="0" y="552" width="950" height="30"/>
<rect class="band" data-step="19" x="0" y="582" width="950" height="30"/>
<rect class="band shaded" data-step="20" x="0" y="612" width="950" height="30"/>
<rect class="band" data-step="21" x="0" y="642" width="950" height="30"/>
<rect class="band shaded" data-step="22" x="0" y="672" width="950" height="30"/>
<rect class="band" data-step="23" x="0" y="702" width="950" height="30"/>
<rect class="band shaded" data-step="24" x="0" y="732" width="950" height="30"/>
<rect class="band" data-step="25" x="0" y="762" width="950" height="30"/>
<rect class="band shaded" data-step="26" x="0" y="792" width="950" height="30"/>
<rect class="band" data-step="27" x="0" y="822" width="950" height="30"/>
<rect class="band shaded" data-step="28" x="0" y="852" width="950" height="30"/>
<rect class="band" data-step="29" x="0" y="882" width="950" height="30"/>
</g>
<line class="lifeline own" data-role="coordinator" x1="140" y1="34" x2="140" y2="48"/>
<line class="lifeline own" data-role="coordinator" x1="140" y1="66" x2="140" y2="78"/>
<line class="lifeline own" data-role="coordinator" x1="140" y1="96" x2="140" y2="108"/>
<line class="lifeline own" data-role="coordinator" x1="140" y1="126" x2="140" y2="228"/>
<line class="lifeline own" data-role="coordinator" x1="140" y1="246" x2="140" y2="858"/>
<line class="lifeline own" data-role="coordinator" x1="140" y1="876" x2="140" y2="888"/>
<line class="lifeline own" data-role="coordinator" x1="140" y1="906" x2="140" y2="912"/>
<line class="lifeline" data-role="site" x1="318" y1="34" x2="318" y2="168"/>
<line class="lifeline" data-role="site" x1="318" y1="186" x2="318" y2="318"/>
<line class="lifeline" data-role="site" x1="318" y1="336" x2="318" y2="348"/>
<line class="lifeline" data-role="site" x1="318" y1="366" x2="318" y2="378"/>
<line class="lifeline" data-role="site" x1="318" y1="396" x2="318" y2="408"/>
<line class="lifeline" data-role="site" x1="318" y1="426" x2="318" y2="438"/>
<line class="lifeline" data-role="site" x1="318" y1="456" x2="318" y2="558"/>
<line class="lifeline" data-role="site" x1="318" y1="576" x2="318" y2="798"/>
<line class="lifeline" data-role="site" x1="318" y1="816" x2="318" y2="912"/>
<line class="lifeline" data-role="link" x1="496" y1="34" x2="496" y2="168"/>
<line class="lifeline" data-role="link" x1="496" y1="186" x2="496" y2="498"/>
<line class="lifeline" data-role="link" x1="496" y1="516" x2="496" y2="798"/>
<line class="lifeline" data-role="link" x1="496" y1="816" x2="496" y2="912"/>
<line class="lifeline" data-role="merge" x1="674" y1="34" x2="674" y2="168"/>
<line class="lifeline" data-role="merge" x1="674" y1="186" x2="674" y2="618"/>
<line class="lifeline" data-role="merge" x1="674" y1="636" x2="674" y2="798"/>
<line class="lifeline" data-role="merge" x1="674" y1="816" x2="674" y2="912"/>
<line class="lifeline" data-role="recipient" x1="852" y1="34" x2="852" y2="168"/>
<line class="lifeline" data-role="recipient" x1="852" y1="186" x2="852" y2="678"/>
<line class="lifeline" data-role="recipient" x1="852" y1="696" x2="852" y2="708"/>
<line class="lifeline" data-role="recipient" x1="852" y1="726" x2="852" y2="798"/>
<line class="lifeline" data-role="recipient" x1="852" y1="816" x2="852" y2="912"/>
<g class="row" data-step="1">
<text class="number" x="28" y="61">1</text>
<g class="pill command" data-role="coordinator"><rect x="102.3" y="48" width="75.4" height="18" rx="9"/><text x="140" y="61">pprl init</text></g>
</g>
<g class="row" data-step="2">
<text class="number" x="28" y="91">2</text>
<g class="pill command" data-role="coordinator"><rect x="92.4" y="78" width="95.2" height="18" rx="9"/><text x="140" y="91">pprl bundles</text></g>
</g>
<g class="row" data-step="3">
<text class="number" x="28" y="121">3</text>
<g class="pill command" data-role="coordinator"><rect x="95.7" y="108" width="88.6" height="18" rx="9"/><text x="140" y="121">pprl guides</text></g>
</g>
<g class="row" data-step="4">
<text class="number" x="28" y="151">4</text>
<g class="arrow email" data-from="coordinator" data-to="site"><path d="M 143 137 L 154 137" stroke-width="2.25"/><path d="M 269.6 137 L 306 137" stroke-width="2.25"/><polygon points="315,137 306,133.5 306,140.5"/></g>
<g class="arrow email" data-from="coordinator" data-to="link"><path d="M 143 143.67 L 154 143.67" stroke-width="2.25"/><path d="M 269.6 143.67 L 484 143.67" stroke-width="2.25"/><polygon points="493,143.67 484,140.17 484,147.17"/></g>
<g class="arrow email" data-from="coordinator" data-to="merge"><path d="M 143 150.33 L 154 150.33" stroke-width="2.25"/><path d="M 269.6 150.33 L 662 150.33" stroke-width="2.25"/><polygon points="671,150.33 662,146.83 662,153.83"/></g>
<g class="arrow email" data-from="coordinator" data-to="recipient"><path d="M 143 157 L 154 157" stroke-width="2.25"/><path d="M 269.6 157 L 840 157" stroke-width="2.25"/><polygon points="849,157 840,153.5 840,160.5"/></g>
<text class="label" x="211.8" y="151">Bundle and guide</text>
</g>
<g class="row faded" data-step="5">
<text class="number" x="28" y="181">5</text>
<g class="pill command" data-role="site"><rect x="280.3" y="168" width="75.4" height="18" rx="9"/><text x="318" y="181">pprl init</text></g>
<g class="pill command" data-role="link"><rect x="458.3" y="168" width="75.4" height="18" rx="9"/><text x="496" y="181">pprl init</text></g>
<g class="pill command" data-role="merge"><rect x="636.3" y="168" width="75.4" height="18" rx="9"/><text x="674" y="181">pprl init</text></g>
<g class="pill command" data-role="recipient"><rect x="814.3" y="168" width="75.4" height="18" rx="9"/><text x="852" y="181">pprl init</text></g>
</g>
<g class="row" data-step="6">
<text class="number" x="28" y="211">6</text>
<g class="arrow email" data-from="recipient" data-to="coordinator"><path d="M 152 197 L 228 197" stroke-width="2.25"/><path d="M 304 197 L 849 197" stroke-width="2.25"/><polygon points="143,197 152,193.5 152,200.5"/></g>
<g class="arrow email" data-from="merge" data-to="coordinator"><path d="M 152 203.67 L 228 203.67" stroke-width="2.25"/><path d="M 304 203.67 L 671 203.67" stroke-width="2.25"/><polygon points="143,203.67 152,200.17 152,207.17"/></g>
<g class="arrow email" data-from="link" data-to="coordinator"><path d="M 152 210.33 L 228 210.33" stroke-width="2.25"/><path d="M 304 210.33 L 493 210.33" stroke-width="2.25"/><polygon points="143,210.33 152,206.83 152,213.83"/></g>
<g class="arrow email" data-from="site" data-to="coordinator"><path d="M 152 217 L 228 217" stroke-width="2.25"/><path d="M 304 217 L 315 217" stroke-width="2.25"/><polygon points="143,217 152,213.5 152,220.5"/></g>
<text class="label" x="266" y="211">Public key</text>
</g>
<g class="row" data-step="7">
<text class="number" x="28" y="241">7</text>
<g class="pill command" data-role="coordinator"><rect x="92.4" y="228" width="95.2" height="18" rx="9"/><text x="140" y="241">pprl secrets</text></g>
</g>
<g class="row" data-step="8">
<text class="number" x="28" y="271">8</text>
<g class="arrow email" data-from="coordinator" data-to="site"><path d="M 143 267 L 187.7 267" stroke-width="2.25"/><path d="M 270.3 267 L 306 267" stroke-width="2.25"/><polygon points="315,267 306,263.5 306,270.5"/></g>
<text class="label" x="229" y="271">Secret file</text>
</g>
<g class="row" data-step="9">
<text class="number" x="28" y="301">9</text>
<g class="arrow email" data-from="coordinator" data-to="merge"><path d="M 143 287 L 154 287" stroke-width="2.25"/><path d="M 216.8 287 L 311 287 C 314.5 287 314.5 282 318 282 C 321.5 282 321.5 287 325 287 L 489 287 C 492.5 287 492.5 282 496 282 C 499.5 282 499.5 287 503 287 L 662 287" stroke-width="2.25"/><polygon points="671,287 662,283.5 662,290.5"/></g>
<g class="arrow email" data-from="coordinator" data-to="recipient"><path d="M 143 307 L 154 307" stroke-width="2.25"/><path d="M 216.8 307 L 311 307 C 314.5 307 314.5 302 318 302 C 321.5 302 321.5 307 325 307 L 489 307 C 492.5 307 492.5 302 496 302 C 499.5 302 499.5 307 503 307 L 840 307" stroke-width="2.25"/><polygon points="849,307 840,303.5 840,310.5"/></g>
<text class="label" x="185.4" y="301">Key file</text>
</g>
<g class="row faded" data-step="10">
<text class="number" x="28" y="331">10</text>
<g class="pill action" data-role="site"><rect x="267.1" y="318" width="101.8" height="18" rx="9"/><text x="318" y="331">Export tables</text></g>
</g>
<g class="row faded" data-step="11">
<text class="number" x="28" y="361">11</text>
<g class="pill command" data-role="site"><rect x="273.7" y="348" width="88.6" height="18" rx="9"/><text x="318" y="361">pprl select</text></g>
</g>
<g class="row faded" data-step="12">
<text class="number" x="28" y="391">12</text>
<g class="pill action" data-role="site"><rect x="250.6" y="378" width="134.8" height="18" rx="9"/><text x="318" y="391">Export identifiers</text></g>
</g>
<g class="row faded" data-step="13">
<text class="number" x="28" y="421">13</text>
<g class="pill command" data-role="site"><rect x="277" y="408" width="82" height="18" rx="9"/><text x="318" y="421">pprl clean</text></g>
</g>
<g class="row faded" data-step="14">
<text class="number" x="28" y="451">14</text>
<g class="pill command" data-role="site"><rect x="280.3" y="438" width="75.4" height="18" rx="9"/><text x="318" y="451">pprl hash</text></g>
</g>
<g class="row faded" data-step="15">
<text class="number" x="28" y="481">15</text>
<g class="arrow channel" data-from="site" data-to="link"><path d="M 321 477 L 382.2 477" stroke-width="6.5"/><path d="M 431.8 477 L 479 477" stroke-width="6.5"/><polygon points="493,477 479,468.5 479,485.5"/></g>
<text class="label" x="407" y="481">Hashes</text>
</g>
<g class="row faded" data-step="16">
<text class="number" x="28" y="511">16</text>
<g class="pill command" data-role="link"><rect x="458.3" y="498" width="75.4" height="18" rx="9"/><text x="496" y="511">pprl link</text></g>
</g>
<g class="row faded" data-step="17">
<text class="number" x="28" y="541">17</text>
<g class="arrow channel" data-from="link" data-to="site"><path d="M 335 537 L 362.4 537" stroke-width="6.5"/><path d="M 451.6 537 L 493 537" stroke-width="6.5"/><polygon points="321,537 335,528.5 335,545.5"/></g>
<text class="label" x="407" y="541">Linkage file</text>
</g>
<g class="row faded" data-step="18">
<text class="number" x="28" y="571">18</text>
<g class="pill command" data-role="site"><rect x="280.3" y="558" width="75.4" height="18" rx="9"/><text x="318" y="571">pprl pack</text></g>
</g>
<g class="row faded" data-step="19">
<text class="number" x="28" y="601">19</text>
<g class="arrow channel" data-from="site" data-to="merge"><path d="M 321 597 L 484 597 C 490 597 490 589 496 589 C 502 589 502 597 508 597 L 560.2 597" stroke-width="6.5"/><path d="M 609.8 597 L 657 597" stroke-width="6.5"/><polygon points="671,597 657,588.5 657,605.5"/></g>
<text class="label" x="585" y="601">Tables</text>
</g>
<g class="row faded" data-step="20">
<text class="number" x="28" y="631">20</text>
<g class="pill command" data-role="merge"><rect x="633" y="618" width="82" height="18" rx="9"/><text x="674" y="631">pprl merge</text></g>
</g>
<g class="row faded" data-step="21">
<text class="number" x="28" y="661">21</text>
<g class="arrow channel" data-from="merge" data-to="recipient"><path d="M 677 657 L 711.8 657" stroke-width="6.5"/><path d="M 814.2 657 L 835 657" stroke-width="6.5"/><polygon points="849,657 835,648.5 835,665.5"/></g>
<text class="label" x="763" y="661">Merged dataset</text>
</g>
<g class="row faded" data-step="22">
<text class="number" x="28" y="691">22</text>
<g class="pill command" data-role="recipient"><rect x="807.7" y="678" width="88.6" height="18" rx="9"/><text x="852" y="691">pprl unpack</text></g>
</g>
<g class="row faded" data-step="23">
<text class="number" x="28" y="721">23</text>
<g class="pill action" data-role="recipient"><rect x="764.8" y="708" width="174.4" height="18" rx="9"/><text x="852" y="721">Move to approved storage</text></g>
</g>
<g class="row" data-step="24">
<text class="number" x="28" y="751">24</text>
<g class="arrow email" data-from="recipient" data-to="coordinator"><path d="M 152 747 L 184.4 747" stroke-width="2.25"/><path d="M 273.6 747 L 311 747 C 314.5 747 314.5 742 318 742 C 321.5 742 321.5 747 325 747 L 489 747 C 492.5 747 492.5 742 496 742 C 499.5 742 499.5 747 503 747 L 667 747 C 670.5 747 670.5 742 674 742 C 677.5 742 677.5 747 681 747 L 849 747" stroke-width="2.25"/><polygon points="143,747 152,743.5 152,750.5"/></g>
<text class="label" x="229" y="751">Confirmation</text>
</g>
<g class="row" data-step="25">
<text class="number" x="28" y="781">25</text>
<g class="arrow email" data-from="coordinator" data-to="site"><path d="M 143 767 L 154 767" stroke-width="2.25"/><path d="M 276.2 767 L 306 767" stroke-width="2.25"/><polygon points="315,767 306,763.5 306,770.5"/></g>
<g class="arrow email" data-from="coordinator" data-to="link"><path d="M 143 773.67 L 154 773.67" stroke-width="2.25"/><path d="M 276.2 773.67 L 484 773.67" stroke-width="2.25"/><polygon points="493,773.67 484,770.17 484,777.17"/></g>
<g class="arrow email" data-from="coordinator" data-to="merge"><path d="M 143 780.33 L 154 780.33" stroke-width="2.25"/><path d="M 276.2 780.33 L 662 780.33" stroke-width="2.25"/><polygon points="671,780.33 662,776.83 662,783.83"/></g>
<g class="arrow email" data-from="coordinator" data-to="recipient"><path d="M 143 787 L 154 787" stroke-width="2.25"/><path d="M 276.2 787 L 840 787" stroke-width="2.25"/><polygon points="849,787 840,783.5 840,790.5"/></g>
<text class="label" x="215.1" y="781">Signal to wrap up</text>
</g>
<g class="row faded" data-step="26">
<text class="number" x="28" y="811">26</text>
<g class="pill command" data-role="site"><rect x="270.4" y="798" width="95.2" height="18" rx="9"/><text x="318" y="811">pprl destroy</text></g>
<g class="pill command" data-role="link"><rect x="448.4" y="798" width="95.2" height="18" rx="9"/><text x="496" y="811">pprl destroy</text></g>
<g class="pill command" data-role="merge"><rect x="626.4" y="798" width="95.2" height="18" rx="9"/><text x="674" y="811">pprl destroy</text></g>
<g class="pill command" data-role="recipient"><rect x="804.4" y="798" width="95.2" height="18" rx="9"/><text x="852" y="811">pprl destroy</text></g>
</g>
<g class="row" data-step="27">
<text class="number" x="28" y="841">27</text>
<g class="arrow email" data-from="recipient" data-to="coordinator"><path d="M 152 827 L 247.8 827" stroke-width="2.25"/><path d="M 304 827 L 849 827" stroke-width="2.25"/><polygon points="143,827 152,823.5 152,830.5"/></g>
<g class="arrow email" data-from="merge" data-to="coordinator"><path d="M 152 833.67 L 247.8 833.67" stroke-width="2.25"/><path d="M 304 833.67 L 671 833.67" stroke-width="2.25"/><polygon points="143,833.67 152,830.17 152,837.17"/></g>
<g class="arrow email" data-from="link" data-to="coordinator"><path d="M 152 840.33 L 247.8 840.33" stroke-width="2.25"/><path d="M 304 840.33 L 493 840.33" stroke-width="2.25"/><polygon points="143,840.33 152,836.83 152,843.83"/></g>
<g class="arrow email" data-from="site" data-to="coordinator"><path d="M 152 847 L 247.8 847" stroke-width="2.25"/><path d="M 304 847 L 315 847" stroke-width="2.25"/><polygon points="143,847 152,843.5 152,850.5"/></g>
<text class="label" x="275.9" y="841">Receipt</text>
</g>
<g class="row" data-step="28">
<text class="number" x="28" y="871">28</text>
<g class="pill action" data-role="coordinator"><rect x="66" y="858" width="148" height="18" rx="9"/><text x="140" y="871">Read linkage summary</text></g>
</g>
<g class="row" data-step="29">
<text class="number" x="28" y="901">29</text>
<g class="pill command" data-role="coordinator"><rect x="92.4" y="888" width="95.2" height="18" rx="9"/><text x="140" y="901">pprl destroy</text></g>
</g>
<g class="key">
<g class="arrow channel"><line x1="40" y1="931" x2="68" y2="931" stroke-width="6.5"/></g><text x="76" y="935">Secure channel</text>
<g class="arrow email"><line x1="200" y1="931" x2="228" y2="931" stroke-width="2.25"/></g><text x="236" y="935">Encrypted email</text>
<g class="pill command"><rect x="360" y="924" width="28" height="14" rx="7"/></g><text x="396" y="935">pprl command</text>
<g class="pill action"><rect x="520" y="924" width="28" height="14" rx="7"/></g><text x="556" y="935">Other action</text>
</g>
</svg>
```.text)

Files go between two roles in one of two ways: through the pair's secure channel, which only those two people share, or by encrypted email. Each pair in the project sends these:

#table(
  columns: 5,
  table.header([Between], [And], [The first sends], [The second sends], [How]),
  [You], [the site\_a participant: Ana Example (#link("mailto:ana@example.org")[ana\@example.org])], [Bundle and guide; secret file; signal to wrap up], [Public key; receipt], [Encrypted email],
  [You], [the site\_b participant: Ben Example (#link("mailto:ben@example.org")[ben\@example.org])], [Bundle and guide; secret file; signal to wrap up], [Public key; receipt], [Encrypted email],
  [You], [the link agent: Lee Example (#link("mailto:lee@example.org")[lee\@example.org])], [Bundle and guide; signal to wrap up], [Public key; receipt], [Encrypted email],
  [You], [the merge agent: Max Example (#link("mailto:max@example.org")[max\@example.org])], [Bundle and guide; key file; signal to wrap up], [Public key; receipt], [Encrypted email],
  [You], [the recipient: Rae Example (#link("mailto:rae@example.org")[rae\@example.org])], [Bundle and guide; key file; signal to wrap up], [Public key; confirmation; receipt], [Encrypted email],
  [the site\_a participant: Ana Example (#link("mailto:ana@example.org")[ana\@example.org])], [the link agent: Lee Example (#link("mailto:lee@example.org")[lee\@example.org])], [Hashes], [Linkage file], [Secure channel, set up by the link agent],
  [the site\_b participant: Ben Example (#link("mailto:ben@example.org")[ben\@example.org])], [the link agent: Lee Example (#link("mailto:lee@example.org")[lee\@example.org])], [Hashes], [Linkage file], [Secure channel, set up by the link agent],
  [the site\_a participant: Ana Example (#link("mailto:ana@example.org")[ana\@example.org])], [the merge agent: Max Example (#link("mailto:max@example.org")[max\@example.org])], [Tables], [Nothing], [Secure channel, set up by the merge agent],
  [the site\_b participant: Ben Example (#link("mailto:ben@example.org")[ben\@example.org])], [the merge agent: Max Example (#link("mailto:max@example.org")[max\@example.org])], [Tables], [Nothing], [Secure channel, set up by the merge agent],
  [the merge agent: Max Example (#link("mailto:max@example.org")[max\@example.org])], [the recipient: Rae Example (#link("mailto:rae@example.org")[rae\@example.org])], [Merged dataset], [Nothing], [Secure channel, set up by the merge agent],
)

Each channel is set up and tested before the project starts with pprl. If one stops working, its pair writes to you.

== Before the project: the channels

Ask the link agent, Lee Example (#link("mailto:lee@example.org")[lee\@example.org]), to set up a secure channel with each site participant, and the merge agent, Max Example (#link("mailto:max@example.org")[max\@example.org]), to set up one with each site participant and one with the recipient, Rae Example (#link("mailto:rae@example.org")[rae\@example.org]). Participants should verify that they have access.

== #step[A.] Install uv

uv is a tool that installs pprl and what it needs, without changing your computer's own Python. You install it, and run pprl, in a terminal: a window where you type commands and press Enter to run each one.

- On Windows, open PowerShell from the Start menu. Its prompt starts with #code("PS").
- On macOS, open Terminal, in Applications > Utilities.
- On Linux, open your system's terminal.

Later steps open a terminal in a folder. On Windows, open the folder in File Explorer, type #code("powershell") in its address bar, and press Enter. On macOS, right-click the folder in Finder and choose New Terminal at Folder. On Linux, right-click in the folder in your file manager and choose Open in Terminal.

Check whether uv is installed already:

#cmd("uv --version")

If it shows a version, uv is installed: go on to step B. Otherwise, install it. On Windows, run:

#cmd("powershell -ExecutionPolicy ByPass -c \"irm https://astral.sh/uv/install.ps1 | iex\"")

On macOS or Linux, run:

#cmd("curl -LsSf https://astral.sh/uv/install.sh | sh")

Then open a new terminal, and run #ic("uv --version") again: it shows a version.

== #step[B.] Install pprl

Install pprl 3.0.0:

#cmd("uv tool install --compile-bytecode https://github.com/TuftsCTSI/pprl/releases/download/v3.0.0/pprl-3.0.0-py3-none-any.whl")

Open a new terminal, and run #ic("pprl"): it lists its commands. If the terminal says that #ic("pprl") is not found, run #ic("uv tool update-shell"), open a new terminal, and try again.

== #step[C.] Your workspace and the project's settings #pprl-step[(PPRL step 1)]

Your workspace is a new, empty folder you create, such as #file("example-project-coordinator"). It must be somewhere your organization has approved for the project's data, on an encrypted drive, where files can be deleted permanently. Keep it out of search indexing, cloud sync and backups.

#note[Every file in this folder is deleted at the end of the project, so keep nothing else here, such as your notes.

Open no file in your workspace but #file("project.yml"), #file("deployment.yml") and the guides, not even to look: an editor, a spreadsheet or your computer itself can leave copies of a file elsewhere on the disk, such as backup and AutoRecover files or a search index, which pprl cannot delete. To see what a file holds, run #ic("pprl inspect") on it.]

In it, write #file("project.yml"), the project's settings: its sites, each site's id column, the fields to hash and their weights, the threshold, and how each table is merged. List first the site whose records for the study's tables are the most complete and current (then the enrolling site, then the one with the most patients), and note why beside it: the order of the sites breaks every tie in the merge.

Then open a terminal in the folder, and run:

#cmd("pprl init")

Open a terminal in your workspace for every step below.

== #step[D.] The bundles and the guides #pprl-step[(PPRL steps 2 and 3)]

Choose the fields' weights, the hash length, the fill ratio and the threshold on synthetic data, with #ic("pprl synth") and #ic("pprl sweep"). Then write every bundle:

#cmd("pprl bundles")

Write #file("deployment.yml") beside #file("project.yml"): whom each role writes to, and the times. Then write every guide:

#cmd("pprl guides")

Read each role's guide, in its folder in #file("outbox/"), before you send it.

== #step[E.] Send the bundles and guides #pprl-step[(PPRL step 4)]

Send the #file("outbox/") files to each role by encrypted email:

#table(
  columns: 3,
  table.header([To], [Contact], [Files]),
  [the site\_a participant], [Ana Example (#link("mailto:ana@example.org")[ana\@example.org])], [#file("outbox/site_a/site_a.pprl") and #file("outbox/site_a/site_a.guide.pdf")],
  [the site\_b participant], [Ben Example (#link("mailto:ben@example.org")[ben\@example.org])], [#file("outbox/site_b/site_b.pprl") and #file("outbox/site_b/site_b.guide.pdf")],
  [the link agent], [Lee Example (#link("mailto:lee@example.org")[lee\@example.org])], [#file("outbox/link/link.pprl") and #file("outbox/link/link.guide.pdf")],
  [the merge agent], [Max Example (#link("mailto:max@example.org")[max\@example.org])], [#file("outbox/merge/merge.pprl") and #file("outbox/merge/merge.guide.pdf")],
  [the recipient], [Rae Example (#link("mailto:rae@example.org")[rae\@example.org])], [#file("outbox/recipient/recipient.pprl") and #file("outbox/recipient/recipient.guide.pdf")],
)

A site's bundle holds the fields' weights, so it goes to that site's participant only.

== #step[F.] Send the secret and the key files #pprl-step[(PPRL steps 6 to 9)]

Each site participant, the link agent, the merge agent and the recipient sends you a public key by encrypted email. Accept each only from the contact you already know for that role: pprl has no other check of whose it is. Save each in your workspace as #file("site_a.public_key.pprl"), #file("site_b.public_key.pprl"), #file("link.public_key.pprl"), #file("merge.public_key.pprl") and #file("recipient.public_key.pprl"), then run:

#cmd("pprl secrets")

Check that it writes #file("outbox/site_a/site_a.secret.pprl") and #file("outbox/site_b/site_b.secret.pprl"), and the key files for the merge agent and the recipient, such as #file("outbox/merge/merge.keys.pprl"). Send each file by encrypted email:

#table(
  columns: 3,
  table.header([To], [Contact], [File]),
  [the site\_a participant], [Ana Example (#link("mailto:ana@example.org")[ana\@example.org])], [#file("outbox/site_a/site_a.secret.pprl")],
  [the site\_b participant], [Ben Example (#link("mailto:ben@example.org")[ben\@example.org])], [#file("outbox/site_b/site_b.secret.pprl")],
  [the merge agent], [Max Example (#link("mailto:max@example.org")[max\@example.org])], [#file("outbox/merge/merge.keys.pprl")],
  [the recipient], [Rae Example (#link("mailto:rae@example.org")[rae\@example.org])], [#file("outbox/recipient/recipient.keys.pprl")],
)

== #step[G.] At the end of the project #pprl-step[(PPRL steps 24, 25, 27, 28 and 29)]

When the recipient tells you that the merged dataset is stored, around 16:45 on Monday 16 November 2026, tell every site participant, both agents and the recipient that the project's transfers are complete, and that the workspaces may be destroyed. Each destroys its workspace and sends you its receipt. Save each receipt in your workspace, and read it for any sign of a problem with pprl.

The link agent's receipt also holds the linkage summary, after the line "Linkage summary, for the coordinator:", in its last run of link that ended with exit code 0. No one waits on you to read it. Check:

- each pair of sites: same secret, or not checked, and why;
- each pair's linked records, beside the expected overlap in #file("project.yml");
- in the histogram of best scores, a clear gap at the threshold, with few near misses;
- an estimate of false pairs small enough for the study;
- each finding, and the count of groups whose combination of sites few groups share.

If something looks wrong, the project is reviewed.

Delete any copy of the bundles and guides you sent. Each agent deletes its channels. Then, in your workspace, run:

#cmd("pprl destroy")

pprl lists every file in your workspace, asks you to type "yes", and deletes them permanently. It leaves the folder, with only your receipt, #file("outbox/coordinator/coordinator.receipt_<date>.txt"). The receipt holds your workspace's #file("coordinator.log"), and no patient details or secret.

#ic("pprl destroy") cannot delete copies kept by your storage (recycle bins, version history, retention policies and backups; OneDrive keeps deleted files for up to 93 days), so follow these up. Nor can it delete files you sent on, such as hashes at the link agent: each role that receives a file destroys its copy, and confirms that. Your drive's encryption protects data left on the drive after deletion.

== #step[H.] Uninstall pprl

Once your workspace is destroyed, you may uninstall pprl:

#cmd("uv tool uninstall pprl")

== #step[I.] Remove uv

You may also wish to remove uv. First run:

#cmd("uv cache clean", "rm -r \"$(uv python dir)\"", "rm -r \"$(uv tool dir)\"")

Then, on Windows, run:

#cmd("rm $HOME\\.local\\bin\\uv.exe", "rm $HOME\\.local\\bin\\uvx.exe", "rm $HOME\\.local\\bin\\uvw.exe")

On macOS or Linux, run:

#cmd("rm ~/.local/bin/uv ~/.local/bin/uvx")

== Questions

Welcome every question a role writes to you with, however small, and when pprl's message doesn't settle a problem, the role sends you the workspace's log by encrypted email.


#generated-by[This guide was generated at 2026\-11\-16 08:30:00 for Example project by pprl guides, for pprl 3.0.0. If anything in it does not match what pprl shows you, stop, and write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).]
