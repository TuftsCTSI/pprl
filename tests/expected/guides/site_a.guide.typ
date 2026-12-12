#set document(title: [Example project: guide for the site\_a participant], author: "pprl")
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

= Example project: guide for the site\_a participant

#text(fill: muted)[pprl 3.0.0, generated at 2026\-11\-16 08:30:00 UTC\-05:00. Questions: Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).]

#line(length: 100%, stroke: 0.5pt + luma(200))

You are *the site\_a participant* of Example project: you run pprl for site\_a, one of its 2 sites, site\_a and site\_b. No patient's details, and none of your own ids, leave your site.

== Who sends what

Before the first step, each pair\'s channel is set up and tested.

#diagram(```svg
<svg xmlns="http://www.w3.org/2000/svg" class="pprl-process" role="img" viewBox="0 0 950 920" width="950" height="920" aria-labelledby="process-title process-desc">
<title id="process-title">The steps of a project, with the site participant&#x27;s steps highlighted</title>
<desc id="process-desc">1. The coordinator: pprl init.
2. The coordinator: pprl invitations.
3. The coordinator: pprl guides.
4. Invitation and guide, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
5. Each site participant and the link agent and the merge agent and the recipient: pprl init.
6. Public key, by encrypted email, from each site participant and the link agent and the merge agent and the recipient to the coordinator.
7. The coordinator: pprl bundles.
8. Bundle, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
9. Each site participant: Export tables.
10. Each site participant: pprl select.
11. Each site participant: Export identifiers.
12. Each site participant: pprl clean.
13. Each site participant: pprl hash.
14. Hashes, through the pair&#x27;s secure channel, from each site participant to the link agent.
15. The link agent: pprl link.
16. Linkage file, through the pair&#x27;s secure channel, from the link agent to each site participant.
17. Each site participant: pprl pack.
18. Tables, through the pair&#x27;s secure channel, from each site participant to the merge agent.
19. The merge agent: pprl merge.
20. Merged dataset, through the pair&#x27;s secure channel, from the merge agent to the recipient.
21. The recipient: pprl unpack.
22. The recipient: Move to approved storage.
23. Confirmation, by encrypted email, from the recipient to the coordinator.
24. Signal to wrap up, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
25. Each site participant and the link agent and the merge agent and the recipient: pprl destroy.
26. Receipt, by encrypted email, from each site participant and the link agent and the merge agent and the recipient to the coordinator.
27. The coordinator: pprl report.
28. The coordinator: pprl destroy.</desc>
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
<rect class="backdrop" x="0" y="0" width="950" height="920"/>
<text class="number-heading" x="28" y="22">Step</text>
<g class="lane" data-role="coordinator"><rect x="60" y="2" width="160" height="32" rx="4"/><text x="140" y="22">Coordinator</text></g>
<g class="lane own" data-role="site"><rect x="238" y="2" width="160" height="32" rx="4"/><text x="318" y="22">Site participant</text></g>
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
</g>
<line class="lifeline" data-role="coordinator" x1="140" y1="34" x2="140" y2="48"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="66" x2="140" y2="78"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="96" x2="140" y2="108"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="126" x2="140" y2="228"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="246" x2="140" y2="828"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="846" x2="140" y2="858"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="876" x2="140" y2="882"/>
<line class="lifeline own" data-role="site" x1="318" y1="34" x2="318" y2="168"/>
<line class="lifeline own" data-role="site" x1="318" y1="186" x2="318" y2="288"/>
<line class="lifeline own" data-role="site" x1="318" y1="306" x2="318" y2="318"/>
<line class="lifeline own" data-role="site" x1="318" y1="336" x2="318" y2="348"/>
<line class="lifeline own" data-role="site" x1="318" y1="366" x2="318" y2="378"/>
<line class="lifeline own" data-role="site" x1="318" y1="396" x2="318" y2="408"/>
<line class="lifeline own" data-role="site" x1="318" y1="426" x2="318" y2="528"/>
<line class="lifeline own" data-role="site" x1="318" y1="546" x2="318" y2="768"/>
<line class="lifeline own" data-role="site" x1="318" y1="786" x2="318" y2="882"/>
<line class="lifeline" data-role="link" x1="496" y1="34" x2="496" y2="168"/>
<line class="lifeline" data-role="link" x1="496" y1="186" x2="496" y2="468"/>
<line class="lifeline" data-role="link" x1="496" y1="486" x2="496" y2="768"/>
<line class="lifeline" data-role="link" x1="496" y1="786" x2="496" y2="882"/>
<line class="lifeline" data-role="merge" x1="674" y1="34" x2="674" y2="168"/>
<line class="lifeline" data-role="merge" x1="674" y1="186" x2="674" y2="588"/>
<line class="lifeline" data-role="merge" x1="674" y1="606" x2="674" y2="768"/>
<line class="lifeline" data-role="merge" x1="674" y1="786" x2="674" y2="882"/>
<line class="lifeline" data-role="recipient" x1="852" y1="34" x2="852" y2="168"/>
<line class="lifeline" data-role="recipient" x1="852" y1="186" x2="852" y2="648"/>
<line class="lifeline" data-role="recipient" x1="852" y1="666" x2="852" y2="678"/>
<line class="lifeline" data-role="recipient" x1="852" y1="696" x2="852" y2="768"/>
<line class="lifeline" data-role="recipient" x1="852" y1="786" x2="852" y2="882"/>
<g class="row faded" data-step="1">
<text class="number" x="28" y="61">1</text>
<g class="pill command" data-role="coordinator"><rect x="102.3" y="48" width="75.4" height="18" rx="9"/><text x="140" y="61">pprl init</text></g>
</g>
<g class="row faded" data-step="2">
<text class="number" x="28" y="91">2</text>
<g class="pill command" data-role="coordinator"><rect x="79.2" y="78" width="121.6" height="18" rx="9"/><text x="140" y="91">pprl invitations</text></g>
</g>
<g class="row faded" data-step="3">
<text class="number" x="28" y="121">3</text>
<g class="pill command" data-role="coordinator"><rect x="95.7" y="108" width="88.6" height="18" rx="9"/><text x="140" y="121">pprl guides</text></g>
</g>
<g class="row" data-step="4">
<text class="number" x="28" y="151">4</text>
<g class="arrow email" data-from="coordinator" data-to="site"><path d="M 143 137 L 154 137" stroke-width="2.25"/><path d="M 296 137 L 306 137" stroke-width="2.25"/><polygon points="315,137 306,133.5 306,140.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><path d="M 143 143.67 L 154 143.67" stroke-width="2.25"/><path d="M 296 143.67 L 484 143.67" stroke-width="2.25"/><polygon points="493,143.67 484,140.17 484,147.17"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><path d="M 143 150.33 L 154 150.33" stroke-width="2.25"/><path d="M 296 150.33 L 662 150.33" stroke-width="2.25"/><polygon points="671,150.33 662,146.83 662,153.83"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><path d="M 143 157 L 154 157" stroke-width="2.25"/><path d="M 296 157 L 840 157" stroke-width="2.25"/><polygon points="849,157 840,153.5 840,160.5"/></g>
<text class="label" x="225" y="151">Invitation and guide</text>
</g>
<g class="row" data-step="5">
<text class="number" x="28" y="181">5</text>
<g class="pill command" data-role="site"><rect x="280.3" y="168" width="75.4" height="18" rx="9"/><text x="318" y="181">pprl init</text></g>
<g class="pill command" data-role="link"><rect x="458.3" y="168" width="75.4" height="18" rx="9"/><text x="496" y="181">pprl init</text></g>
<g class="pill command" data-role="merge"><rect x="636.3" y="168" width="75.4" height="18" rx="9"/><text x="674" y="181">pprl init</text></g>
<g class="pill command" data-role="recipient"><rect x="814.3" y="168" width="75.4" height="18" rx="9"/><text x="852" y="181">pprl init</text></g>
</g>
<g class="row" data-step="6">
<text class="number" x="28" y="211">6</text>
<g class="arrow email faded" data-from="recipient" data-to="coordinator"><path d="M 152 197 L 228 197" stroke-width="2.25"/><path d="M 304 197 L 849 197" stroke-width="2.25"/><polygon points="143,197 152,193.5 152,200.5"/></g>
<g class="arrow email faded" data-from="merge" data-to="coordinator"><path d="M 152 203.67 L 228 203.67" stroke-width="2.25"/><path d="M 304 203.67 L 671 203.67" stroke-width="2.25"/><polygon points="143,203.67 152,200.17 152,207.17"/></g>
<g class="arrow email faded" data-from="link" data-to="coordinator"><path d="M 152 210.33 L 228 210.33" stroke-width="2.25"/><path d="M 304 210.33 L 493 210.33" stroke-width="2.25"/><polygon points="143,210.33 152,206.83 152,213.83"/></g>
<g class="arrow email" data-from="site" data-to="coordinator"><path d="M 152 217 L 228 217" stroke-width="2.25"/><path d="M 304 217 L 315 217" stroke-width="2.25"/><polygon points="143,217 152,213.5 152,220.5"/></g>
<text class="label" x="266" y="211">Public key</text>
</g>
<g class="row faded" data-step="7">
<text class="number" x="28" y="241">7</text>
<g class="pill command" data-role="coordinator"><rect x="92.4" y="228" width="95.2" height="18" rx="9"/><text x="140" y="241">pprl bundles</text></g>
</g>
<g class="row" data-step="8">
<text class="number" x="28" y="271">8</text>
<g class="arrow email" data-from="coordinator" data-to="site"><path d="M 143 257 L 154 257" stroke-width="2.25"/><path d="M 203.6 257 L 306 257" stroke-width="2.25"/><polygon points="315,257 306,253.5 306,260.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><path d="M 143 263.67 L 154 263.67" stroke-width="2.25"/><path d="M 203.6 263.67 L 484 263.67" stroke-width="2.25"/><polygon points="493,263.67 484,260.17 484,267.17"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><path d="M 143 270.33 L 154 270.33" stroke-width="2.25"/><path d="M 203.6 270.33 L 662 270.33" stroke-width="2.25"/><polygon points="671,270.33 662,266.83 662,273.83"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><path d="M 143 277 L 154 277" stroke-width="2.25"/><path d="M 203.6 277 L 840 277" stroke-width="2.25"/><polygon points="849,277 840,273.5 840,280.5"/></g>
<text class="label" x="178.8" y="271">Bundle</text>
</g>
<g class="row" data-step="9">
<text class="number" x="28" y="301">9</text>
<g class="pill action" data-role="site"><rect x="267.1" y="288" width="101.8" height="18" rx="9"/><text x="318" y="301">Export tables</text></g>
</g>
<g class="row" data-step="10">
<text class="number" x="28" y="331">10</text>
<g class="pill command" data-role="site"><rect x="273.7" y="318" width="88.6" height="18" rx="9"/><text x="318" y="331">pprl select</text></g>
</g>
<g class="row" data-step="11">
<text class="number" x="28" y="361">11</text>
<g class="pill action" data-role="site"><rect x="250.6" y="348" width="134.8" height="18" rx="9"/><text x="318" y="361">Export identifiers</text></g>
</g>
<g class="row" data-step="12">
<text class="number" x="28" y="391">12</text>
<g class="pill command" data-role="site"><rect x="277" y="378" width="82" height="18" rx="9"/><text x="318" y="391">pprl clean</text></g>
</g>
<g class="row" data-step="13">
<text class="number" x="28" y="421">13</text>
<g class="pill command" data-role="site"><rect x="280.3" y="408" width="75.4" height="18" rx="9"/><text x="318" y="421">pprl hash</text></g>
</g>
<g class="row" data-step="14">
<text class="number" x="28" y="451">14</text>
<g class="arrow channel" data-from="site" data-to="link"><path d="M 321 447 L 382.2 447" stroke-width="6.5"/><path d="M 431.8 447 L 479 447" stroke-width="6.5"/><polygon points="493,447 479,438.5 479,455.5"/></g>
<text class="label" x="407" y="451">Hashes</text>
</g>
<g class="row faded" data-step="15">
<text class="number" x="28" y="481">15</text>
<g class="pill command" data-role="link"><rect x="458.3" y="468" width="75.4" height="18" rx="9"/><text x="496" y="481">pprl link</text></g>
</g>
<g class="row" data-step="16">
<text class="number" x="28" y="511">16</text>
<g class="arrow channel" data-from="link" data-to="site"><path d="M 335 507 L 362.4 507" stroke-width="6.5"/><path d="M 451.6 507 L 493 507" stroke-width="6.5"/><polygon points="321,507 335,498.5 335,515.5"/></g>
<text class="label" x="407" y="511">Linkage file</text>
</g>
<g class="row" data-step="17">
<text class="number" x="28" y="541">17</text>
<g class="pill command" data-role="site"><rect x="280.3" y="528" width="75.4" height="18" rx="9"/><text x="318" y="541">pprl pack</text></g>
</g>
<g class="row" data-step="18">
<text class="number" x="28" y="571">18</text>
<g class="arrow channel" data-from="site" data-to="merge"><path d="M 321 567 L 484 567 C 490 567 490 559 496 559 C 502 559 502 567 508 567 L 560.2 567" stroke-width="6.5"/><path d="M 609.8 567 L 657 567" stroke-width="6.5"/><polygon points="671,567 657,558.5 657,575.5"/></g>
<text class="label" x="585" y="571">Tables</text>
</g>
<g class="row faded" data-step="19">
<text class="number" x="28" y="601">19</text>
<g class="pill command" data-role="merge"><rect x="633" y="588" width="82" height="18" rx="9"/><text x="674" y="601">pprl merge</text></g>
</g>
<g class="row faded" data-step="20">
<text class="number" x="28" y="631">20</text>
<g class="arrow channel" data-from="merge" data-to="recipient"><path d="M 677 627 L 711.8 627" stroke-width="6.5"/><path d="M 814.2 627 L 835 627" stroke-width="6.5"/><polygon points="849,627 835,618.5 835,635.5"/></g>
<text class="label" x="763" y="631">Merged dataset</text>
</g>
<g class="row faded" data-step="21">
<text class="number" x="28" y="661">21</text>
<g class="pill command" data-role="recipient"><rect x="807.7" y="648" width="88.6" height="18" rx="9"/><text x="852" y="661">pprl unpack</text></g>
</g>
<g class="row faded" data-step="22">
<text class="number" x="28" y="691">22</text>
<g class="pill action" data-role="recipient"><rect x="764.8" y="678" width="174.4" height="18" rx="9"/><text x="852" y="691">Move to approved storage</text></g>
</g>
<g class="row faded" data-step="23">
<text class="number" x="28" y="721">23</text>
<g class="arrow email" data-from="recipient" data-to="coordinator"><path d="M 152 717 L 184.4 717" stroke-width="2.25"/><path d="M 273.6 717 L 311 717 C 314.5 717 314.5 712 318 712 C 321.5 712 321.5 717 325 717 L 489 717 C 492.5 717 492.5 712 496 712 C 499.5 712 499.5 717 503 717 L 667 717 C 670.5 717 670.5 712 674 712 C 677.5 712 677.5 717 681 717 L 849 717" stroke-width="2.25"/><polygon points="143,717 152,713.5 152,720.5"/></g>
<text class="label" x="229" y="721">Confirmation</text>
</g>
<g class="row" data-step="24">
<text class="number" x="28" y="751">24</text>
<g class="arrow email" data-from="coordinator" data-to="site"><path d="M 143 737 L 154 737" stroke-width="2.25"/><path d="M 276.2 737 L 306 737" stroke-width="2.25"/><polygon points="315,737 306,733.5 306,740.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><path d="M 143 743.67 L 154 743.67" stroke-width="2.25"/><path d="M 276.2 743.67 L 484 743.67" stroke-width="2.25"/><polygon points="493,743.67 484,740.17 484,747.17"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><path d="M 143 750.33 L 154 750.33" stroke-width="2.25"/><path d="M 276.2 750.33 L 662 750.33" stroke-width="2.25"/><polygon points="671,750.33 662,746.83 662,753.83"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><path d="M 143 757 L 154 757" stroke-width="2.25"/><path d="M 276.2 757 L 840 757" stroke-width="2.25"/><polygon points="849,757 840,753.5 840,760.5"/></g>
<text class="label" x="215.1" y="751">Signal to wrap up</text>
</g>
<g class="row" data-step="25">
<text class="number" x="28" y="781">25</text>
<g class="pill command" data-role="site"><rect x="270.4" y="768" width="95.2" height="18" rx="9"/><text x="318" y="781">pprl destroy</text></g>
<g class="pill command" data-role="link"><rect x="448.4" y="768" width="95.2" height="18" rx="9"/><text x="496" y="781">pprl destroy</text></g>
<g class="pill command" data-role="merge"><rect x="626.4" y="768" width="95.2" height="18" rx="9"/><text x="674" y="781">pprl destroy</text></g>
<g class="pill command" data-role="recipient"><rect x="804.4" y="768" width="95.2" height="18" rx="9"/><text x="852" y="781">pprl destroy</text></g>
</g>
<g class="row" data-step="26">
<text class="number" x="28" y="811">26</text>
<g class="arrow email faded" data-from="recipient" data-to="coordinator"><path d="M 152 797 L 247.8 797" stroke-width="2.25"/><path d="M 304 797 L 849 797" stroke-width="2.25"/><polygon points="143,797 152,793.5 152,800.5"/></g>
<g class="arrow email faded" data-from="merge" data-to="coordinator"><path d="M 152 803.67 L 247.8 803.67" stroke-width="2.25"/><path d="M 304 803.67 L 671 803.67" stroke-width="2.25"/><polygon points="143,803.67 152,800.17 152,807.17"/></g>
<g class="arrow email faded" data-from="link" data-to="coordinator"><path d="M 152 810.33 L 247.8 810.33" stroke-width="2.25"/><path d="M 304 810.33 L 493 810.33" stroke-width="2.25"/><polygon points="143,810.33 152,806.83 152,813.83"/></g>
<g class="arrow email" data-from="site" data-to="coordinator"><path d="M 152 817 L 247.8 817" stroke-width="2.25"/><path d="M 304 817 L 315 817" stroke-width="2.25"/><polygon points="143,817 152,813.5 152,820.5"/></g>
<text class="label" x="275.9" y="811">Receipt</text>
</g>
<g class="row faded" data-step="27">
<text class="number" x="28" y="841">27</text>
<g class="pill command" data-role="coordinator"><rect x="95.7" y="828" width="88.6" height="18" rx="9"/><text x="140" y="841">pprl report</text></g>
</g>
<g class="row faded" data-step="28">
<text class="number" x="28" y="871">28</text>
<g class="pill command" data-role="coordinator"><rect x="92.4" y="858" width="95.2" height="18" rx="9"/><text x="140" y="871">pprl destroy</text></g>
</g>
<g class="key">
<g class="arrow channel"><line x1="40" y1="901" x2="68" y2="901" stroke-width="6.5"/></g><text x="76" y="905">Secure channel</text>
<g class="arrow email"><line x1="200" y1="901" x2="228" y2="901" stroke-width="2.25"/></g><text x="236" y="905">Encrypted email</text>
<g class="pill command"><rect x="360" y="894" width="28" height="14" rx="7"/></g><text x="396" y="905">pprl command</text>
<g class="pill action"><rect x="520" y="894" width="28" height="14" rx="7"/></g><text x="556" y="905">Other action</text>
</g>
</svg>
```.text)

Files go between two roles in one of two ways: through the pair's secure channel, which only those two people share, or by encrypted email. You send and receive these:

#table(
  columns: 5,
  table.header([With], [Contact], [You send], [You receive], [How]),
  [the coordinator], [Jo Example (#link("mailto:jo@example.org")[jo\@example.org])], [Public key; receipt], [Invitation and guide; bundle; signal to wrap up], [Encrypted email],
  [the link agent], [Lee Example (#link("mailto:lee@example.org")[lee\@example.org])], [Hashes], [Linkage file], [Secure channel, set up by the link agent],
  [the merge agent], [Max Example (#link("mailto:max@example.org")[max\@example.org])], [Tables], [Nothing], [Secure channel, set up by the merge agent],
)

Each channel is set up and tested before the project starts with pprl. If one stops working, write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).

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

Then open a new terminal, and run #ic("uv --version") again: it shows a version. If a step fails, or your computer restricts what you can install, write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).

== #step[B.] Install pprl

Install pprl 3.0.0:

#cmd("uv tool install --compile-bytecode https://github.com/TuftsCTSI/pprl/releases/download/v3.0.0/pprl-3.0.0-py3-none-any.whl")

Open a new terminal, and run #ic("pprl"): it lists its commands. If the terminal says that #ic("pprl") is not found, run #ic("uv tool update-shell"), open a new terminal, and try again. If a step fails, or your computer restricts what you can install, write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).

== #step[C.] Create your workspace #pprl-step[(PPRL steps 4 and 5)]

Jo Example sends you your invitation, #file("site_a.invitation.pprl"), and this guide by encrypted email.

Your workspace is a new, empty folder you create, such as #file("example-project-site_a"). It must be somewhere your organization has approved for the project's data, on an encrypted drive, where files can be deleted permanently. Keep it out of search indexing, cloud sync and backups.

#note[Every file in this folder is deleted at the end of the project, so keep nothing else here, such as your notes.

Open no file in your workspace but #file("site_a.set_aside.csv") (step H), not even to look: an editor, a spreadsheet or your computer itself can leave copies of a file elsewhere on the disk, such as backup and AutoRecover files or a search index, which pprl cannot delete. To see what a file holds, run #ic("pprl inspect") on it.]

Put the invitation in the folder, open a terminal there, and run:

#cmd("pprl init")

Check that it shows your role and site\_a. Open a terminal in your workspace for every step below.

== #step[D.] Exchange your public key for your bundle #pprl-step[(PPRL steps 6 and 8)]

+ Send #file("outbox/coordinator/site_a.public_key.pprl"), your public key, to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]) by encrypted email.
+ Once every role's key is in, Jo Example sends you your bundle, #file("site_a.bundle.pprl"), by encrypted email: your settings, and the project's secret, locked to your key. Save it in your workspace under that name, without opening it, and never forward it.

Never send or copy your private key, #file("site_a.private_key.pprl"): it unlocks the secret.

== #step[E.] Export your tables #pprl-step[(PPRL step 9)]

Save each table in your workspace's #file("tables/") folder as CSV UTF-8 (in Excel, File > Save As > "CSV UTF-8"), keyed by your own ids, with an empty cell for each unknown value. Close each file once it is saved.

- #file("tables/scores.csv"): exactly the columns #code("person_id") and #code("score"); one row for each #code("person_id"). Only rows where #code("score") is not empty are kept.

== #step[F.] Select the study's rows #pprl-step[(PPRL step 10)]

#cmd("pprl select")

pprl keeps the rows the project's rules keep, in #file("site_a.selected.pprl"), which is never sent. Do what each warning says.

== #step[G.] Export your patient file #pprl-step[(PPRL step 11)]

Save one row for each patient, keyed by the same ids as your tables, in your workspace as #file("patients.csv"), as CSV UTF-8, and close it. It may hold more patients than the study's: pprl leaves out the rest. Use exactly these columns, named exactly so, with capitals as shown:

#table(
  columns: 2,
  table.header([Column], [What it holds]),
  [#code("person_id")], [Your own id for the patient. Never empty, and on one row only.],
  [#code("name")], [As your records have it. Empty if unknown.],
  [#code("city")], [As your records have it. Empty if unknown.],
  [#code("state")], [2 capital letters, such as MA. Empty if unknown.],
  [#code("zip")], [5 digits, such as 02111: in Excel, format the column as text. Empty if unknown.],
  [#code("dob")], [yyyy\-mm\-dd, such as 1990\-03\-15. Empty if unknown.],
)

Where your records split a column in two, such as first and last names, join them with a space.

== #step[H.] Clean your patient file #pprl-step[(PPRL step 12)]

#cmd("pprl clean")

pprl gives each of the study's patients a random study id, in #file("site_a.clean.pprl"), which is never sent. It writes the rows it could not use to #file("site_a.set_aside.csv"), with each row's number, your id and the reason: open this file, and give it to your data team to fix the records. Do what each warning says.

== #step[I.] Hash your patients #pprl-step[(PPRL step 13)]

#cmd("pprl hash")

pprl writes #file("outbox/link/site_a.hashes.pprl"). Check that it hashes every patient #ic("pprl clean") kept, and do what each warning says.

== #step[J.] Send your hashes #pprl-step[(PPRL step 14)]

Send #file("outbox/link/site_a.hashes.pprl"), as it is, to the link agent, Lee Example (#link("mailto:lee@example.org")[lee\@example.org]), over a secure channel. Send nothing else. Never open it, and leave it in your #file("outbox/") folder: #ic("pprl pack") checks it.

Never run #ic("pprl clean") again: the study ids would no longer match your linkage file.

== #step[K.] Wait for your linkage file #pprl-step[(PPRL step 16)]

Lee Example (#link("mailto:lee@example.org")[lee\@example.org]) sends you your linkage file, #file("site_a.linkage.pprl"), over a secure channel. Save it in your workspace under that name, without opening it. Then delete it from the channel, including the service's own trash and version history.

== #step[L.] Pack your tables #pprl-step[(PPRL step 17)]

Once your linkage file is in your workspace, run:

#cmd("pprl pack")

pprl needs the linkage file to key each person's rows the same way at every site. It writes #file("outbox/merge/site_a.tables.pprl"). Do what each warning says.

== #step[M.] Send your tables #pprl-step[(PPRL step 18)]

Send #file("outbox/merge/site_a.tables.pprl"), as it is, to the merge agent, Max Example (#link("mailto:max@example.org")[max\@example.org]), over a secure channel. Send nothing else from your workspace, and leave every file in it as it is.

== #step[N.] At the end of the project #pprl-step[(PPRL steps 24 to 26)]

*Do not run #ic("pprl destroy") until Jo Example tells you that the project's transfers are complete.* Then delete every copy outside your workspace of a file you sent or received, emptying deleted items:

- your hashes and your tables;
- your invitation and your bundle;
- any in your downloads folder or in messages.

Then, in your workspace, run:

#cmd("pprl destroy")

pprl lists every file in your workspace, asks you to type "yes", and deletes them permanently. It leaves the folder, with only your receipt, #file("outbox/coordinator/site_a.receipt.txt"). The receipt holds your workspace's #file("site_a.log"), and no patient details or secret.

#ic("pprl destroy") cannot delete copies kept by your storage (recycle bins, version history, retention policies and backups; OneDrive keeps deleted files for up to 93 days), so follow these up. Nor can it delete files you sent on, such as hashes at the link agent: each role that receives a file destroys its copy, and confirms that. Your drive's encryption protects data left on the drive after deletion.

Send your receipt to Jo Example by encrypted email. You may then delete the folder.

== #step[O.] Uninstall pprl

Once your workspace is destroyed, you may uninstall pprl:

#cmd("uv tool uninstall pprl")

== #step[P.] Remove uv

You may also wish to remove uv. First run:

#cmd("uv cache clean", "rm -r \"$(uv python dir)\"", "rm -r \"$(uv tool dir)\"")

Then, on Windows, run:

#cmd("rm $HOME\\.local\\bin\\uv.exe", "rm $HOME\\.local\\bin\\uvx.exe", "rm $HOME\\.local\\bin\\uvw.exe")

On macOS or Linux, run:

#cmd("rm ~/.local/bin/uv ~/.local/bin/uvx")

== Questions

Write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]) about anything unclear, however small: a step in this guide, a message you did not expect, or anything that did not seem right. Each question helps the project. If pprl stops with a problem and its message doesn't settle it, send #file("site_a.log"), in your workspace, to Jo Example by encrypted email: it holds what pprl showed you, and no patient details or secret.


#generated-by[This guide was generated at 2026\-11\-16 08:30:00 UTC\-05:00 for Example project by pprl guides, for pprl 3.0.0. If anything in it does not match what pprl shows you, stop, and write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).]
