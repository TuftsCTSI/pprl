# Walkthrough

This is hands-on training for developers and coordinators. You'll run a complete project on synthetic (made-up) data, playing every role yourself, from the coordinator's first command to the last workspace being destroyed.

This example project links two sites' patients then merges each site's OMOP `observation_period` table into one dataset.

Any pprl commands should be run in the role's subdirectory (which you'll create during the walkthrough).

In a real project, each person plays one role, follows their own guide, and sends files to other roles over a secure channel. Here, you play every role, so the steps come in two kinds:

- **A role's step**, such as "Site participants and integration agent: create the workspaces", is what each of those roles' guides says to do.
- **A transfer**, such as "Transfer: site participants → coordinator", would involve a transfer between 2 parties over a secure channel. To simulate this in the walkthrough, you will simply copy the files between folders on your own system.

Each copy command names only the folder it copies into, ending in `/`, so the file keeps its name. The folder must already exist. The commands work in a macOS or Linux terminal, and in PowerShell on Windows.

## Before you start

1. Clone the repository, and run `uv sync` in it.
2. Activate the environment, so that `pprl` runs as a command: `source .venv/bin/activate` on macOS or Linux, or `.venv\Scripts\Activate.ps1` in PowerShell. Activation lasts for the terminal session, across `cd`. Activate again in each new terminal you open.
3. Create the folder `build/walkthrough/` inside your clone (git ignores `build/`). Every path below is relative to `build/walkthrough/`.

## Step 1. Coordinator: creates the workspace

> **Guide:** coordinator guide, step C.

The coordinator's workspace is a new folder holding the project's settings, in a file called `project.yml`.

From `build/walkthrough`, run:

```text
mkdir coordinator
```

Create `coordinator/project.yml`:

```yaml
name: Walkthrough project
id: person_id
sites: [site_a, site_b]
recipients: [site_a]
fields:
  name: 0.45
  city: 0.10
  state: {weight: 0.05, type: state}
  zip: {weight: 0.15, type: zip}
  dob: {weight: 0.25, type: date}
hash_length: 1024
fill_ratio: 1.0
threshold: 0.90
expected_overlap: 0.20
secret_check: true
tables:
  observation_period:
    primary_key: [person_id]
    keep:
      - not_empty: observation_period_start_date
      - not_empty: observation_period_end_date
    censor: [observation_period_id]
    column:
      observation_period_id: {drop: true}
      observation_period_start_date:
        rank_by: [{take_earliest: {column: observation_period_start_date}}]
      observation_period_end_date:
        rank_by: [{take_latest: {column: observation_period_end_date}}]
      period_type_concept_id: {tether: observation_period_end_date}
```

What these settings mean:

- **`id`** names the column in each site's exports that holds the site's own patient id.
- **`fields`** are the identifying details to hash, each with a weight. The fields share the hash's bits in proportion to their weights; in total they set `fill_ratio` × `hash_length` bits.
- **`expected_overlap`** is the the predicted proportion of the smaller site's records that will be linked.
- **`secret_check`** makes `link` check that every site used the same secret. Leave it `true` unless the project uses `record_salt`.
- **`hash_length`, `fill_ratio` and `threshold`**, along with the weights, are just example values here.
- **`tables`** describes each clinical table the sites send. Each site's table must have exactly the columns listed under `column`, plus the primary key.
  - **`keep`** says which rows belong in the study: here, periods with both a start and an end date.
  - **`censor`** lists columns that each site empties before anything leaves the site. `observation_period_id` is a site's own number, meaningless anywhere else.
  - **`column`** tells the integration agent how to combine a person's rows from different sites. The merged period covers every site's: the earliest start date and the latest end date. `period_type_concept_id` is tethered to the end date, so it comes from the same row. `observation_period_id` is dropped from the merged table. The order of the rules sets the order of the merged table's columns.

In `coordinator`, run:

```text
pprl init
```

Because the folder holds `project.yml` and no bundle, `init` makes it the coordinator's workspace for a new project.

## Step 2. Coordinator: writes the bundles

> **Guide:** coordinator guide, step D.

Before writing the bundles, the coordinator can try the project's settings on synthetic patient data, described in `synth.yml`. Here, the same data also stands in for what each site would export.

Create `coordinator/synth.yml`:

```yaml
seed: 2026
sites: [site_a, site_b]
outputs: [omop, patients]
generated_individuals:
  - sites: [site_a, site_b]
    count: 100
  - sites: [site_a]
    count: 900
  - sites: [site_b]
    count: 900
pii:
  name:
    typos: {rate: 0.05, max_edits: 1}
```

This scenario creates 1,900 people:

- 100 with records at both sites
- 900 more at site_a only
- 900 more at site_b only

So each site has 1,000 patients, of whom only 100 are at the other site too. Some names get a typo, as real records do. The fixed `seed` means you get the same people every time.

In `coordinator`, run:

```text
pprl synth
pprl bundles
```

- `synth` reads `synth.yml` and writes a folder for each site: `coordinator/synth/site_a/` and `coordinator/synth/site_b/`. Each holds the site's patient file, `patients.csv`, and the site's OMOP tables, in `OMOP/`. They stand in for each site's exports. This project uses only `OMOP/observation_period.csv`; leave the other tables where they are. A person shared by both sites has the same `person_id` at both, which would not apply to a real project. Here, it lets you check the linkage against the truth.
- `bundles` writes each role's bundle: `coordinator/outbox/site_a/site_a.pprl`, `coordinator/outbox/site_b/site_b.pprl` and `coordinator/outbox/integration/integration.pprl`. None of them contains the secret.

A workspace's `outbox/` folder only ever holds files that its role sends to another role, in one folder for each role it sends to.

## Step 3. Coordinator: writes the guides

> **Guide:** coordinator guide, step D.

Each role follows a guide written for this project, covering what to install, which files to export or expect, which commands to run, and what to send to whom, and when. The guides are generated from `project.yml`, plus a second file describing how the project runs: contacts and planned times. `contacts` names one person for each role, including each site participant; wherever a guide says to send a file, it names the person who receives it. Questions always go to the coordinator. `times` fills in the schedule in each guide, and the planned time of each step: no command reads them, so they never stop a step from running early or late. The times are planned in Eastern time, and pprl does not convert them to any other time zone.

Create `coordinator/deployment.yml`:

```yaml
contacts:
  coordinator: {name: Jo Example, email: jo@example.org}
  site_a: {name: Ana Example, email: ana@example.org}
  site_b: {name: Ben Example, email: ben@example.org}
  integration: {name: Lee Example, email: lee@example.org}
times:
  bundles: 2026-11-16 09:00
  secrets: 2026-11-16 09:30
  hash: 2026-11-16 12:00
  link: 2026-11-16 14:00
  pack: 2026-11-16 15:00
  merge: 2026-11-16 16:30
  destroy: 2026-11-16 17:00
```

In `coordinator`, run:

```text
pprl guides
```

`guides` writes a guide for each other role next to its bundle, such as `coordinator/outbox/site_a/site_a.guide.html`. The coordinator's own guide, `coordinator/coordinator.guide.html`, is never sent. Open the guides in a browser: each one lists exactly the files and commands that its role uses in the steps below.

## Step 4. Transfer: coordinator → every role

> **Guide:** coordinator guide, step E; site guide, step C; integration guide, step C.

The coordinator sends each role exactly the files in the role's outbox folder: the bundle and the guide. Each role saves them in a new, empty folder: the workspace-to-be.

From `build/walkthrough`, run:

```text
mkdir site_a
mkdir site_b
mkdir integration
cp coordinator/outbox/site_a/* site_a/
cp coordinator/outbox/site_b/* site_b/
cp coordinator/outbox/integration/* integration/
```

## Step 5. Site participants and integration agent: create the workspaces

> **Guide:** site guide, step C; integration guide, step C.

In `site_a`, run:

```text
pprl init
```

In `site_b`, run:

```text
pprl init
```

In `integration`, run:

```text
pprl init
```

`init` reads the role, and a site's name, from the bundle, makes the folder a workspace, and lists the files it created. At each site, among them is a key pair, which is used to deliver the project's secret safely:

- `site_a/site_a.private_key.pprl`: the private key, which never leaves the workspace
- `site_a/outbox/coordinator/site_a.public_key.pprl`: the public key, to send to the coordinator

The integration agent makes the workspace as soon as the bundle arrives, ready for the sites' hashes. It links and merges in this one workspace.

## Step 6. Transfer: site participants → coordinator

> **Guide:** site guide, step D; coordinator guide, step F.

The sites hash with a shared secret, which must reach each site participant without anyone else being able to read it. So each site participant sends the site's public key to the coordinator over a secure channel, and the coordinator accepts it only from that site's known contact.

From `build/walkthrough`, run:

```text
cp site_a/outbox/coordinator/site_a.public_key.pprl coordinator/
cp site_b/outbox/coordinator/site_b.public_key.pprl coordinator/
```

## Step 7. Coordinator: makes the secret files

> **Guide:** coordinator guide, step F.

In `coordinator`, run:

```text
pprl secrets
```

`secrets` creates the project's single secret, locks a copy to each site's public key, and writes `coordinator/outbox/site_a/site_a.secret.pprl` and `coordinator/outbox/site_b/site_b.secret.pprl`. It keeps no copy of the secret, so only each site can unlock that site's file.

## Step 8. Transfer: coordinator → site participants

> **Guide:** coordinator guide, step F; site guide, step D.

The coordinator sends each site participant that site's secret file over a secure channel. From `build/walkthrough`, run:

```text
cp coordinator/outbox/site_a/site_a.secret.pprl site_a/
cp coordinator/outbox/site_b/site_b.secret.pprl site_b/
```

## Step 9. Data teams: export the tables

> **Guide:** site guide, step E.

Each site's data team exports the clinical tables that the guide asks for, keyed by the site's own `person_id`s. The site participant saves each table in the workspace's `tables` folder. Here, the synthetic files from step 2 stand in for the exports.

From `build/walkthrough`, run:

```text
mkdir site_a/tables
cp coordinator/synth/site_a/OMOP/observation_period.csv site_a/tables/
mkdir site_b/tables
cp coordinator/synth/site_b/OMOP/observation_period.csv site_b/tables/
```

## Step 10. Site participants: select

> **Guide:** site guide, step F.

In `site_a`, run:

```text
pprl select
```

In `site_b`, run:

```text
pprl select
```

`select` decides who is in the study, so it comes first.

- It checks that each table has exactly the columns the bundle names, and that no two rows share a primary key.
- It keeps only the rows the project's `keep` rules allow, and reports how many rows each rule left out. Here, it keeps all 1,000 rows at each site: every synthetic period has both dates.
- It empties the censored column, `observation_period_id`.
- It writes the kept rows to `site_a.selected.pprl` (or site_b's), which never leaves the workspace.

The patients with a kept row are the study's patients. Only they will be cleaned and hashed.

## Step 11. Data teams: export the patient files

> **Guide:** site guide, step G.

Each site's data team exports the patient file, with the identifying details the guide asks for. The site participant saves it in the workspace as `patients.csv`.

From `build/walkthrough`, run:

```text
cp coordinator/synth/site_a/patients.csv site_a/
cp coordinator/synth/site_b/patients.csv site_b/
```

## Step 12. Site participants: clean

> **Guide:** site guide, step H.

In `site_a`, run:

```text
pprl clean
```

In `site_b`, run:

```text
pprl clean
```

`clean` standardizes the patient file.

- It leaves out patients who aren't in the study (here, none).
- It replaces each `person_id` with a `study_id`: a random shuffle of 1 to 1,000, drawn separately at each site.
- It writes `site_a.clean.pprl` (or site_b's), holding the cleaned rows ready to hash and the table pairing each `person_id` with its `study_id`. This file never leaves the workspace.
- It also writes `site_a.set_aside.csv`, listing rows it couldn't use (here, none). It's the one file in the workspace to open.

## Step 13. Site participants: hash

> **Guide:** site guide, step I.

In `site_a`, run:

```text
pprl hash
```

In `site_b`, run:

```text
pprl hash
```

`hash` unlocks the secret with the site's private key, and writes `outbox/integration/site_a.hashes.pprl` (or site_b's): each of the 1,000 records' `study_id` and its hash, and nothing else.

All of the files these steps write are pprl files. To see what one holds, run `pprl inspect` on it.

## Step 14. Transfer: site participants → integration

> **Guide:** site guide, step J; integration guide, step D.

Each site participant sends the hashes to the integration agent. The site's tables are packed only once its linkage file arrives (step 17), and then sent straight on (step 18).

From `build/walkthrough`, run:

```text
cp site_a/outbox/integration/site_a.hashes.pprl integration/
cp site_b/outbox/integration/site_b.hashes.pprl integration/
```

## Step 15. Integration agent: links

> **Guide:** integration guide, step D.

In `integration`, run:

```text
pprl link
```

`link` compares the two sites' hashes and writes a linkage file for each site, `outbox/site_a/site_a.linkage.pprl` and `outbox/site_b/site_b.linkage.pprl`. Each gives every one of its site's 1,000 `study_id`s a random group id. It links 100 pairs, one record from each site: the two records of a pair share a group id, and every other record has one of its own. Then it deletes the hash files. To see what site_a's linkage file holds, and which hash files it was made from, run `pprl inspect outbox/site_a/site_a.linkage.pprl`.

`link` also writes the linkage summary to the integration agent's log, and only there: the same-secret check, the count of linked records for each pair of sites, the best scores, the estimate of false pairs, the expected overlap, any findings, such as a pair of sites that linked no records, and a histogram of best scores. It holds counts only, never a record or a hash. The integration agent can act on none of it, so `link` doesn't show it: the coordinator reads it in the integration agent's receipt (step 27).

## Step 16. Transfer: integration → site participants

> **Guide:** integration guide, step E; site guide, step K.

The integration agent sends each site participant the site's linkage file.

From `build/walkthrough`, run:

```text
cp integration/outbox/site_a/site_a.linkage.pprl site_a/
cp integration/outbox/site_b/site_b.linkage.pprl site_b/
```

## Step 17. Site participants: pack

> **Guide:** site guide, step L.

Each site participant packs the site's tables once its linkage file is in. In `site_a`, run:

```text
pprl pack
```

In `site_b`, run:

```text
pprl pack
```

`pack` checks that the linkage file was linked from the hashes the site sent, still in `outbox/integration/`. It re-checks the rows `select` kept against the project's rules, and writes them to `outbox/integration/site_a.tables.pprl` (or site_b's), with each `person_id` replaced by a person key. The person key is made with the project's secret from the group id that the linkage file gives the patient's `study_id`, so a linked person's rows have the same person key at both sites. Neither the site's own ids nor its `study_id`s leave the site.

## Step 18. Transfer: site participants → integration

> **Guide:** site guide, step M; integration guide, step F.

From `build/walkthrough`, run:

```text
cp site_a/outbox/integration/site_a.tables.pprl integration/
cp site_b/outbox/integration/site_b.tables.pprl integration/
```

## Step 19. Integration agent: merges

> **Guide:** integration guide, step F.

Once every site's tables are in, the integration agent merges them. In `integration`, run:

```text
pprl merge
```

First, `merge` checks that every site's tables were packed with linkage files from the same run of `link`. Then it writes `outbox/site_a/site_a.merged.pprl`, the merged dataset for site_a, the project's one recipient, locked to site_a's public key. Its table, `observation_period`, has one row per person:

- Each person gets a new `person_id`, a random shuffle of 1 to the number of people, so neither the sites' ids nor the person keys remain.
- The 100 linked people each get a single row, combining their two sites' periods.
- The 1,800 records that linked to no other (each site's 900 unshared people) each have a person key of their own, and become a person of their own.
- In all, 2,000 site rows become 1,900 merged rows.

`merge` also reports, for each column, how many merged rows had different values at the two sites. Here, there are none. With no clinical events, `synth` gives each person a single one-day period, on their date of birth, at both sites. So the earliest-start and latest-end rules have nothing to choose between. It's a useful check, though: every linked pair agreeing on a date of birth is more evidence that the links are true matches.

Now open `integration/integration.log`. It holds every run in this workspace since `init`, line for line as the terminal showed it, with two differences:

- the folder's name, and anything else you typed, are written as `<withheld>`
- technical details, marked `[INFO]`, help the coordinator find what went wrong if there's a problem

## Step 20. Transfer: integration → site_a

> **Guide:** integration guide, step G; site_a guide, step N.

Steps 20 to 23 are for recipient sites only: here, site_a. The integration agent sends site_a its merged dataset file. From `build/walkthrough`, run:

```text
cp integration/outbox/site_a/site_a.merged.pprl site_a/
```

## Step 21. site_a participant: unpacks the merged dataset

> **Guide:** site_a guide, step N.

In `site_a`, run:

```text
pprl unpack
```

`unpack` checks that the merged file was made from the tables that site_a sent, `site_a/outbox/integration/site_a.tables.pprl`, and unlocks it with site_a's private key. It writes the folder `site_a/merged/`, with one CSV file for each table: here, `merged/observation_period.csv`, with the 1,900 merged rows.

## Step 22. site_a participant: stores the merged dataset

> **Guide:** site_a guide, step O.

In a real project, the site_a participant now moves `merged/` to the storage the organization has approved for the merged dataset, before opening any file in it. Here, the data is made up, so open `merged/observation_period.csv` where it is. site_a's `pprl destroy`, in step 25, deletes it.

## Step 23. Transfer: site_a participant → coordinator

> **Guide:** site_a guide, step O; coordinator guide, step G.

The site_a participant tells the coordinator that the merged dataset is stored. There is no file to copy; in a real project, it's a message.

## Step 24. Transfer: coordinator → every role

> **Guide:** coordinator guide, step G; site_a guide, step P; site_b guide, step N; integration guide, step H.

Once every recipient site says that the merged dataset is stored, the coordinator signals each site participant and the integration agent to wrap up: the project's transfers are complete, and the workspaces may be destroyed. No role destroys a workspace before this. There is no file to copy; in a real project, it's a message.

## Step 25. Site participants and integration agent: destroy the workspaces

> **Guide:** site_a guide, step P; site_b guide, step N; integration guide, step H.

In `site_a`, run:

```text
pprl destroy
```

In `site_b`, run:

```text
pprl destroy
```

In `integration`, run:

```text
pprl destroy
```

At each site, this deletes every file in the workspace. Each workspace keeps only its receipt, in `outbox/coordinator/`.

## Step 26. Transfer: every role → coordinator

> **Guide:** site_a guide, step P; site_b guide, step N; integration guide, step H; coordinator guide, step G.

Each site participant and the integration agent sends their receipt to the coordinator. From `build/walkthrough`, run:

```text
cp site_a/outbox/coordinator/site_a.receipt_*.txt coordinator/
cp site_b/outbox/coordinator/site_b.receipt_*.txt coordinator/
cp integration/outbox/coordinator/integration.receipt_*.txt coordinator/
```

## Step 27. Coordinator: reads the linkage summary

> **Guide:** coordinator guide, step G.

The coordinator reviews the receipts for any issues. The integration agent's receipt includes a summary of the linkage quality. If something looks wrong, the project is reviewed.

## Step 28. Coordinator: destroys the workspace

> **Guide:** coordinator guide, step G.

With every receipt read, the coordinator destroys the coordinator workspace.

In `coordinator`, run:

```text
pprl destroy
```

This deletes the receipts the coordinator received, along with everything else, and leaves only the coordinator's receipt, `coordinator/outbox/coordinator/coordinator.receipt_<date>.txt`.

Every workspace now holds only its receipt. In a real project, the only copy of the data left is the merged dataset, in each recipient site's approved storage: the study's dataset. Here, you can delete `build/walkthrough/` when you're done.

## Next steps

`uv run python -m tests.playground demo` runs a project like this one automatically, and `uv run python -m tests.playground list` lists individual usability scenarios to run. The README lists various commands you can run. [roles.md](roles.md) sets out who receives what in a project, which roles one person may hold together, and what pprl's encryption protects.
