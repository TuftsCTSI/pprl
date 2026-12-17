#set document(title: [Example project: guide for the site\_a participant], author: "pprl")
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

= Example project: guide for the site\_a participant

#text(fill: muted)[pprl-kit 5.0.0. Questions: Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).]

#line(length: 100%, stroke: 0.5pt + luma(200))

You are *the site\_a participant* of Example project: you run pprl for site\_a, one of its 2 sites, site\_a and site\_b.

== The whole process

Before the first step, each pair\'s channel is set up and tested. Each row is a step of the project. Your own role's lane is highlighted, and the steps you take no part in are faded.

#diagram(```svg
<svg xmlns="http://www.w3.org/2000/svg" class="pprl-process" role="img" viewBox="0 0 950 1202" width="950" height="1202" aria-labelledby="process-title process-desc">
<title id="process-title">The steps of a project, with the site participant&#x27;s steps highlighted</title>
<desc id="process-desc">1. The coordinator: pprl init.
2. The coordinator: pprl invite.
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
14. Hash file, through the pair&#x27;s secure channel, from each site participant to the link agent.
15. The link agent: pprl link.
16. Linkage file, through the pair&#x27;s secure channel, from the link agent to each site participant.
17. Each site participant: pprl pack.
18. Tables file, through the pair&#x27;s secure channel, from each site participant to the merge agent.
19. The merge agent: pprl merge.
20. Merge file, through the pair&#x27;s secure channel, from the merge agent to the recipient.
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
.pprl-process .channel polygon { fill: #1f6aa5; }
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
</style>
<rect class="backdrop" x="0" y="0" width="950" height="1202"/>
<text class="number-heading" x="28" y="22">Step</text>
<g class="lane" data-role="coordinator"><rect x="60" y="2" width="160" height="32" rx="4"/><text x="140" y="22">Coordinator</text></g>
<g class="lane own" data-role="site"><rect x="238" y="2" width="160" height="32" rx="4"/><text x="318" y="22">Site participant</text></g>
<g class="lane" data-role="link"><rect x="416" y="2" width="160" height="32" rx="4"/><text x="496" y="22">Link agent</text></g>
<g class="lane" data-role="merge"><rect x="594" y="2" width="160" height="32" rx="4"/><text x="674" y="22">Merge agent</text></g>
<g class="lane" data-role="recipient"><rect x="772" y="2" width="160" height="32" rx="4"/><text x="852" y="22">Recipient</text></g>
<g class="bands">
<rect class="band" data-step="1" x="0" y="42" width="950" height="40"/>
<rect class="band shaded" data-step="2" x="0" y="82" width="950" height="40"/>
<rect class="band" data-step="3" x="0" y="122" width="950" height="40"/>
<rect class="band shaded" data-step="4" x="0" y="162" width="950" height="40"/>
<rect class="band" data-step="5" x="0" y="202" width="950" height="40"/>
<rect class="band shaded" data-step="6" x="0" y="242" width="950" height="40"/>
<rect class="band" data-step="7" x="0" y="282" width="950" height="40"/>
<rect class="band shaded" data-step="8" x="0" y="322" width="950" height="40"/>
<rect class="band" data-step="9" x="0" y="362" width="950" height="40"/>
<rect class="band shaded" data-step="10" x="0" y="402" width="950" height="40"/>
<rect class="band" data-step="11" x="0" y="442" width="950" height="40"/>
<rect class="band shaded" data-step="12" x="0" y="482" width="950" height="40"/>
<rect class="band" data-step="13" x="0" y="522" width="950" height="40"/>
<rect class="band shaded" data-step="14" x="0" y="562" width="950" height="40"/>
<rect class="band" data-step="15" x="0" y="602" width="950" height="40"/>
<rect class="band shaded" data-step="16" x="0" y="642" width="950" height="40"/>
<rect class="band" data-step="17" x="0" y="682" width="950" height="40"/>
<rect class="band shaded" data-step="18" x="0" y="722" width="950" height="40"/>
<rect class="band" data-step="19" x="0" y="762" width="950" height="40"/>
<rect class="band shaded" data-step="20" x="0" y="802" width="950" height="40"/>
<rect class="band" data-step="21" x="0" y="842" width="950" height="40"/>
<rect class="band shaded" data-step="22" x="0" y="882" width="950" height="40"/>
<rect class="band" data-step="23" x="0" y="922" width="950" height="40"/>
<rect class="band shaded" data-step="24" x="0" y="962" width="950" height="40"/>
<rect class="band" data-step="25" x="0" y="1002" width="950" height="40"/>
<rect class="band shaded" data-step="26" x="0" y="1042" width="950" height="40"/>
<rect class="band" data-step="27" x="0" y="1082" width="950" height="40"/>
<rect class="band shaded" data-step="28" x="0" y="1122" width="950" height="40"/>
</g>
<line class="lifeline" data-role="coordinator" x1="140" y1="34" x2="140" y2="53"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="71" x2="140" y2="93"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="111" x2="140" y2="133"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="151" x2="140" y2="293"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="311" x2="140" y2="1093"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="1111" x2="140" y2="1133"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="1151" x2="140" y2="1162"/>
<line class="lifeline own" data-role="site" x1="318" y1="34" x2="318" y2="213"/>
<line class="lifeline own" data-role="site" x1="318" y1="231" x2="318" y2="373"/>
<line class="lifeline own" data-role="site" x1="318" y1="391" x2="318" y2="413"/>
<line class="lifeline own" data-role="site" x1="318" y1="431" x2="318" y2="453"/>
<line class="lifeline own" data-role="site" x1="318" y1="471" x2="318" y2="493"/>
<line class="lifeline own" data-role="site" x1="318" y1="511" x2="318" y2="533"/>
<line class="lifeline own" data-role="site" x1="318" y1="551" x2="318" y2="693"/>
<line class="lifeline own" data-role="site" x1="318" y1="711" x2="318" y2="1013"/>
<line class="lifeline own" data-role="site" x1="318" y1="1031" x2="318" y2="1162"/>
<line class="lifeline" data-role="link" x1="496" y1="34" x2="496" y2="213"/>
<line class="lifeline" data-role="link" x1="496" y1="231" x2="496" y2="613"/>
<line class="lifeline" data-role="link" x1="496" y1="631" x2="496" y2="727"/>
<line class="lifeline" data-role="link" x1="496" y1="757" x2="496" y2="1013"/>
<line class="lifeline" data-role="link" x1="496" y1="1031" x2="496" y2="1162"/>
<line class="lifeline" data-role="merge" x1="674" y1="34" x2="674" y2="213"/>
<line class="lifeline" data-role="merge" x1="674" y1="231" x2="674" y2="773"/>
<line class="lifeline" data-role="merge" x1="674" y1="791" x2="674" y2="1013"/>
<line class="lifeline" data-role="merge" x1="674" y1="1031" x2="674" y2="1162"/>
<line class="lifeline" data-role="recipient" x1="852" y1="34" x2="852" y2="213"/>
<line class="lifeline" data-role="recipient" x1="852" y1="231" x2="852" y2="853"/>
<line class="lifeline" data-role="recipient" x1="852" y1="871" x2="852" y2="893"/>
<line class="lifeline" data-role="recipient" x1="852" y1="911" x2="852" y2="1013"/>
<line class="lifeline" data-role="recipient" x1="852" y1="1031" x2="852" y2="1162"/>
<g class="row faded" data-step="1">
<text class="number" x="28" y="66">1</text>
<g class="pill command" data-role="coordinator"><rect x="102.3" y="53" width="75.4" height="18" rx="9"/><text x="140" y="66">pprl init</text></g>
</g>
<g class="row faded" data-step="2">
<text class="number" x="28" y="106">2</text>
<g class="pill command" data-role="coordinator"><rect x="95.7" y="93" width="88.6" height="18" rx="9"/><text x="140" y="106">pprl invite</text></g>
</g>
<g class="row faded" data-step="3">
<text class="number" x="28" y="146">3</text>
<g class="pill command" data-role="coordinator"><rect x="95.7" y="133" width="88.6" height="18" rx="9"/><text x="140" y="146">pprl guides</text></g>
</g>
<g class="row" data-step="4">
<text class="number" x="28" y="186">4</text>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><line x1="144" y1="167" x2="838" y2="167"/><polygon points="848,167 838,162.5 838,171.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><line x1="144" y1="177" x2="660" y2="177"/><polygon points="670,177 660,172.5 660,181.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><line x1="144" y1="187" x2="482" y2="187"/><polygon points="492,187 482,182.5 482,191.5"/></g>
<g class="arrow email" data-from="coordinator" data-to="site"><line x1="144" y1="197" x2="304" y2="197"/><polygon points="314,197 304,192.5 304,201.5"/></g>
<rect class="label-back shaded" x="150" y="164" width="142" height="36"/>
<text class="label" x="221" y="186">Invitation and guide</text>
</g>
<g class="row" data-step="5">
<text class="number" x="28" y="226">5</text>
<g class="pill command" data-role="site"><rect x="280.3" y="213" width="75.4" height="18" rx="9"/><text x="318" y="226">pprl init</text></g>
<g class="pill command faded" data-role="link"><rect x="458.3" y="213" width="75.4" height="18" rx="9"/><text x="496" y="226">pprl init</text></g>
<g class="pill command faded" data-role="merge"><rect x="636.3" y="213" width="75.4" height="18" rx="9"/><text x="674" y="226">pprl init</text></g>
<g class="pill command faded" data-role="recipient"><rect x="814.3" y="213" width="75.4" height="18" rx="9"/><text x="852" y="226">pprl init</text></g>
</g>
<g class="row" data-step="6">
<text class="number" x="28" y="266">6</text>
<g class="arrow email" data-from="site" data-to="coordinator"><line x1="314" y1="247" x2="154" y2="247"/><polygon points="144,247 154,242.5 154,251.5"/></g>
<g class="arrow email faded" data-from="link" data-to="coordinator"><line x1="492" y1="257" x2="154" y2="257"/><polygon points="144,257 154,252.5 154,261.5"/></g>
<g class="arrow email faded" data-from="merge" data-to="coordinator"><line x1="670" y1="267" x2="154" y2="267"/><polygon points="144,267 154,262.5 154,271.5"/></g>
<g class="arrow email faded" data-from="recipient" data-to="coordinator"><line x1="848" y1="277" x2="154" y2="277"/><polygon points="144,277 154,272.5 154,281.5"/></g>
<rect class="label-back shaded" x="232" y="244" width="76" height="36"/>
<text class="label" x="270" y="266">Public key</text>
</g>
<g class="row faded" data-step="7">
<text class="number" x="28" y="306">7</text>
<g class="pill command" data-role="coordinator"><rect x="92.4" y="293" width="95.2" height="18" rx="9"/><text x="140" y="306">pprl bundles</text></g>
</g>
<g class="row" data-step="8">
<text class="number" x="28" y="346">8</text>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><line x1="144" y1="327" x2="838" y2="327"/><polygon points="848,327 838,322.5 838,331.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><line x1="144" y1="337" x2="660" y2="337"/><polygon points="670,337 660,332.5 660,341.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><line x1="144" y1="347" x2="482" y2="347"/><polygon points="492,347 482,342.5 482,351.5"/></g>
<g class="arrow email" data-from="coordinator" data-to="site"><line x1="144" y1="357" x2="304" y2="357"/><polygon points="314,357 304,352.5 304,361.5"/></g>
<rect class="label-back shaded" x="150" y="324" width="49.6" height="36"/>
<text class="label" x="174.8" y="346">Bundle</text>
</g>
<g class="row" data-step="9">
<text class="number" x="28" y="386">9</text>
<g class="pill action" data-role="site"><rect x="267.1" y="373" width="101.8" height="18" rx="9"/><text x="318" y="386">Export tables</text></g>
</g>
<g class="row" data-step="10">
<text class="number" x="28" y="426">10</text>
<g class="pill command" data-role="site"><rect x="273.7" y="413" width="88.6" height="18" rx="9"/><text x="318" y="426">pprl select</text></g>
</g>
<g class="row" data-step="11">
<text class="number" x="28" y="466">11</text>
<g class="pill action" data-role="site"><rect x="250.6" y="453" width="134.8" height="18" rx="9"/><text x="318" y="466">Export identifiers</text></g>
</g>
<g class="row" data-step="12">
<text class="number" x="28" y="506">12</text>
<g class="pill command" data-role="site"><rect x="277" y="493" width="82" height="18" rx="9"/><text x="318" y="506">pprl clean</text></g>
</g>
<g class="row" data-step="13">
<text class="number" x="28" y="546">13</text>
<g class="pill command" data-role="site"><rect x="280.3" y="533" width="75.4" height="18" rx="9"/><text x="318" y="546">pprl hash</text></g>
</g>
<g class="row" data-step="14">
<text class="number" x="28" y="586">14</text>
<g class="arrow channel" data-from="site" data-to="link"><polygon points="326,567 475,567 475,562 488,582 475,602 475,597 326,597"/><text class="label" x="400.5" y="586">Hash file</text></g>
</g>
<g class="row faded" data-step="15">
<text class="number" x="28" y="626">15</text>
<g class="pill command" data-role="link"><rect x="458.3" y="613" width="75.4" height="18" rx="9"/><text x="496" y="626">pprl link</text></g>
</g>
<g class="row" data-step="16">
<text class="number" x="28" y="666">16</text>
<g class="arrow channel" data-from="link" data-to="site"><polygon points="488,647 339,647 339,642 326,662 339,682 339,677 488,677"/><text class="label" x="413.5" y="666">Linkage file</text></g>
</g>
<g class="row" data-step="17">
<text class="number" x="28" y="706">17</text>
<g class="pill command" data-role="site"><rect x="280.3" y="693" width="75.4" height="18" rx="9"/><text x="318" y="706">pprl pack</text></g>
</g>
<g class="row" data-step="18">
<text class="number" x="28" y="746">18</text>
<g class="arrow channel" data-from="site" data-to="merge"><polygon points="326,727 653,727 653,722 666,742 653,762 653,757 326,757"/><text class="label" x="489.5" y="746">Tables file</text></g>
</g>
<g class="row faded" data-step="19">
<text class="number" x="28" y="786">19</text>
<g class="pill command" data-role="merge"><rect x="633" y="773" width="82" height="18" rx="9"/><text x="674" y="786">pprl merge</text></g>
</g>
<g class="row faded" data-step="20">
<text class="number" x="28" y="826">20</text>
<g class="arrow channel" data-from="merge" data-to="recipient"><polygon points="682,807 831,807 831,802 844,822 831,842 831,837 682,837"/><text class="label" x="756.5" y="826">Merge file</text></g>
</g>
<g class="row faded" data-step="21">
<text class="number" x="28" y="866">21</text>
<g class="pill command" data-role="recipient"><rect x="807.7" y="853" width="88.6" height="18" rx="9"/><text x="852" y="866">pprl unpack</text></g>
</g>
<g class="row faded" data-step="22">
<text class="number" x="28" y="906">22</text>
<g class="pill action" data-role="recipient"><rect x="764.8" y="893" width="174.4" height="18" rx="9"/><text x="852" y="906">Move to approved storage</text></g>
</g>
<g class="row faded" data-step="23">
<text class="number" x="28" y="946">23</text>
<g class="arrow email" data-from="recipient" data-to="coordinator"><line x1="848" y1="942" x2="154" y2="942"/><polygon points="144,942 154,937.5 154,946.5"/></g>
<rect class="label-back" x="752.8" y="939" width="89.2" height="6"/>
<text class="label" x="797.4" y="946">Confirmation</text>
</g>
<g class="row" data-step="24">
<text class="number" x="28" y="986">24</text>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><line x1="144" y1="967" x2="838" y2="967"/><polygon points="848,967 838,962.5 838,971.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><line x1="144" y1="977" x2="660" y2="977"/><polygon points="670,977 660,972.5 660,981.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><line x1="144" y1="987" x2="482" y2="987"/><polygon points="492,987 482,982.5 482,991.5"/></g>
<g class="arrow email" data-from="coordinator" data-to="site"><line x1="144" y1="997" x2="304" y2="997"/><polygon points="314,997 304,992.5 304,1001.5"/></g>
<rect class="label-back shaded" x="150" y="964" width="122.2" height="36"/>
<text class="label" x="211.1" y="986">Signal to wrap up</text>
</g>
<g class="row" data-step="25">
<text class="number" x="28" y="1026">25</text>
<g class="pill command" data-role="site"><rect x="270.4" y="1013" width="95.2" height="18" rx="9"/><text x="318" y="1026">pprl destroy</text></g>
<g class="pill command faded" data-role="link"><rect x="448.4" y="1013" width="95.2" height="18" rx="9"/><text x="496" y="1026">pprl destroy</text></g>
<g class="pill command faded" data-role="merge"><rect x="626.4" y="1013" width="95.2" height="18" rx="9"/><text x="674" y="1026">pprl destroy</text></g>
<g class="pill command faded" data-role="recipient"><rect x="804.4" y="1013" width="95.2" height="18" rx="9"/><text x="852" y="1026">pprl destroy</text></g>
</g>
<g class="row" data-step="26">
<text class="number" x="28" y="1066">26</text>
<g class="arrow email" data-from="site" data-to="coordinator"><line x1="314" y1="1047" x2="154" y2="1047"/><polygon points="144,1047 154,1042.5 154,1051.5"/></g>
<g class="arrow email faded" data-from="link" data-to="coordinator"><line x1="492" y1="1057" x2="154" y2="1057"/><polygon points="144,1057 154,1052.5 154,1061.5"/></g>
<g class="arrow email faded" data-from="merge" data-to="coordinator"><line x1="670" y1="1067" x2="154" y2="1067"/><polygon points="144,1067 154,1062.5 154,1071.5"/></g>
<g class="arrow email faded" data-from="recipient" data-to="coordinator"><line x1="848" y1="1077" x2="154" y2="1077"/><polygon points="144,1077 154,1072.5 154,1081.5"/></g>
<rect class="label-back shaded" x="251.8" y="1044" width="56.2" height="36"/>
<text class="label" x="279.9" y="1066">Receipt</text>
</g>
<g class="row faded" data-step="27">
<text class="number" x="28" y="1106">27</text>
<g class="pill command" data-role="coordinator"><rect x="95.7" y="1093" width="88.6" height="18" rx="9"/><text x="140" y="1106">pprl report</text></g>
</g>
<g class="row faded" data-step="28">
<text class="number" x="28" y="1146">28</text>
<g class="pill command" data-role="coordinator"><rect x="92.4" y="1133" width="95.2" height="18" rx="9"/><text x="140" y="1146">pprl destroy</text></g>
</g>
<g class="key">
<g class="arrow channel"><polygon points="40,1177 59,1177 59,1172 72,1182 59,1192 59,1187 40,1187"/></g>
<text x="80" y="1186">Secure channel</text>
<g class="arrow email"><line x1="190" y1="1182" x2="212" y2="1182"/><polygon points="222,1182 212,1177.5 212,1186.5"/></g>
<text x="230" y="1186">Encrypted email</text>
<g class="pill command"><rect x="345" y="1175" width="28" height="14" rx="7"/></g>
<text x="381" y="1186">pprl command</text>
<g class="pill action"><rect x="485" y="1175" width="28" height="14" rx="7"/></g>
<text x="521" y="1186">Other action</text>
</g>
</svg>
```.text)

#pagebreak(weak: true)

Write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]) if anything is unclear. To troubleshoot an issue, you can send Jo Example your #file("site_a.log");.

#note[
- Send files only when this guide says to, and only to the person it names.
- Save each file you receive in your workspace. However, if you receive an unexpected file, delete it and notify the coordinator.
- Don't open, rename, move or copy files in your workspace, unless this guide says to. To inspect a file, run #ic("pprl inspect") on it.
- Don't keep any files after the project ends, unless this guide says to.
]

== #step[A.] Install uv

uv is used to install Python and any required packages. Use one of the methods on the installation page, #link("https://docs.astral.sh/uv/getting-started/installation/"). If you encounter any issue, write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).

== #step[B.] Install pprl-kit 5.0.0

#cmd("uv tool install --compile-bytecode pprl-kit==5.0.0")

In a new terminal, run #ic("uv tool update-shell").

== #step[C.] Create your workspace #pprl-step[(PPRL steps 4 and 5)]

Create a new, empty folder in a location that is not covered by search indexing, cloud sync, or backups. Your hard drive must be encrypted.

Save your invitation, #file("site_a.invitation.pprl");, in the folder, open a terminal there, and run:

#cmd("pprl init")

Run every later command in this folder.

== #step[D.] Get your bundle #pprl-step[(PPRL steps 6 and 8)]

Send your public key, #file("outbox/coordinator/site_a.public_key.pprl");, to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]) by encrypted email. Save the bundle Jo Example sends back, #file("site_a.bundle.pprl");, in your workspace.

== #step[E.] Export your tables #pprl-step[(PPRL step 9)]

Prepare a script that writes a CSV for each table below to #file("tables/"); in your workspace. These files are permanently deleted at the end of the project (step N).

- #file("tables/scores.csv");: the columns #code("person_id"); and #code("score");; one row for each #code("person_id");. Only rows where #code("score"); is not empty are kept. #code("score"); must be a number.

Name each column exactly as above. Other columns are ignored.

Leave an unknown value empty, except in a column that identifies a row.

== #step[F.] Select the study's rows #pprl-step[(PPRL step 10)]

#cmd("pprl select")

If it reports any critical issues, fix them in your script, then rerun your script and #ic("pprl select") until all are resolved.

== #step[G.] Export your patient file #pprl-step[(PPRL step 11)]

Prepare a script that exports your patients, from the same records as your tables, to a secure place outside your workspace, then copies the export to #file("patients.csv"); in your workspace. The copy is permanently deleted at the end of the project (step N).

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

== #step[H.] Clean your patient file #pprl-step[(PPRL step 12)]

#cmd("pprl clean")

If it reports any critical issues, fix them in your script, delete #file("site_a.clean.pprl"); (if it was written), then rerun your script and #ic("pprl clean") until all are resolved.

== #step[I.] Hash your patients #pprl-step[(PPRL step 13)]

#cmd("pprl hash")

== #step[J.] Send your hashes #pprl-step[(PPRL step 14)]

Send #file("outbox/link/site_a.hashes.pprl"); to Lee Example (#link("mailto:lee@example.org")[lee\@example.org]) over your secure channel, and keep it in #file("outbox/");. Don't run #ic("pprl clean") again.

== #step[K.] Save your linkage file #pprl-step[(PPRL step 16)]

Save the linkage file Lee Example (#link("mailto:lee@example.org")[lee\@example.org]) sends, #file("site_a.linkage.pprl");, in your workspace.

== #step[L.] Pack your tables #pprl-step[(PPRL step 17)]

#cmd("pprl pack")

== #step[M.] Send your tables #pprl-step[(PPRL step 18)]

Send #file("outbox/merge/site_a.tables.pprl"); to Max Example (#link("mailto:max@example.org")[max\@example.org]) over your secure channel.

== #step[N.] At the end of the project #pprl-step[(PPRL steps 24 to 26)]

When Jo Example says that the process is complete, delete any files you shared or received, then run:

#cmd("pprl destroy")

This deletes every file in your workspace and writes a receipt, #file("outbox/coordinator/site_a.receipt.txt");.

Send your receipt to Jo Example by encrypted email.

== #step[O.] Uninstall pprl-kit

#cmd("uv tool uninstall pprl-kit")

== #step[P.] Remove uv (optional)

Follow uv's own instructions: #link("https://docs.astral.sh/uv/getting-started/installation/#uninstallation")


#generated-by[This guide was generated at 2026\-11\-16 08:30:00 UTC\-05:00 for Example project by pprl guides, for pprl-kit 5.0.0. If anything in it does not match what pprl shows you, stop, and write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).]
