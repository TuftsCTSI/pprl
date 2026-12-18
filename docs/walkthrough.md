# Walkthrough

This is hands-on training for developers and coordinators. Follow it to simulate a complete project with synthetic data.

This example project links two sites' patients then merges each site's OMOP `observation_period` table into one dataset. The project itself serves only as an illustration and is not intended to be a realistic use case.

In a real project, each role would be performed by a different person, each following their own guide on their own machine. Here, you play every role and set up each workspace in a new subdirectory. To simulate file transfers, you copy files between directories.

When the instructions say to copy files, the suggested command should be run from the main directory you create. When the instructions say to run a `pprl` command, run this in the correct role's subdirectory.

## Before you start

1. Clone the repository, and run `uv sync` in it.
2. Activate the environment, so that `pprl` runs as a command: `source .venv/bin/activate` on macOS or Linux, `.venv\Scripts\Activate.ps1` in PowerShell, or `.venv\Scripts\activate.bat` in Command Prompt. Activation lasts for a single terminal session. Alternatively, skip activation and substitute `uv run pprl` wherever this walkthrough uses `pprl`.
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
pprl_version: 5.0.0.dev0
output: merged_dataset
people:
  - {name: Jo Example, email: jo@example.org, role: coordinator}
  - {name: Ana Example, email: ana@example.org, site: site_a}
  - {name: Ben Example, email: ben@example.org, site: site_b}
  - {name: Lee Example, email: lee@example.org, role: link}
  - {name: Max Example, email: max@example.org, role: merge}
  - {name: Rae Example, email: rae@example.org, role: recipient}
waive_role_separation: false
patient_id: person_id
fields:
  name: {type: text, weight: 0.45, required: false}
  city: {type: text, weight: 0.10, required: false}
  state: {type: state, weight: 0.05, required: false}
  zip: {type: zip, weight: 0.15, required: false}
  dob: {type: date, weight: 0.25, required: false}
hashing:
  hash_length: 1024
  fill_ratio: 1.0
  xor_folds: 0
  project_salt: null
  record_salt: null
linkage:
  threshold: 0.90
  expected_overlap: 0.20
site_priority: [site_a, site_b]
tables:
  observation_period:
    primary_key: [person_id]
    keep:
      - not_empty: observation_period_start_date
      - not_empty: observation_period_end_date
    censor: [observation_period_id]
    columns:
      observation_period_id: {drop: true}
      observation_period_start_date:
        prefer: [{earliest: observation_period_start_date}]
      observation_period_end_date:
        prefer: [{latest: observation_period_end_date}]
      period_type_concept_id: {same_row_as: observation_period_end_date}
```

`pprl` has no defaults for these settings: it refuses a file that leaves one out.

What these settings mean:

- **`pprl_version`** is the version of pprl-kit that every participant installs, from PyPI. It must be the version the coordinator is running.
- **`output`** is what the project produces: here, a merged dataset.
- **`people`** lists each participant, with their name, their email address, and the role or site they hold. Only the guides show the names and addresses.
- **`waive_role_separation`** is `false`, since each role is held by a different person.
- **`patient_id`** names the column in each site's exports that holds the site's own patient id.
- **`fields`** are the identifying details to hash, each with its type, its weight, and whether a patient must have a value in it to be linked. The fields share the hash's bits in proportion to their weights; in total they set `fill_ratio` × `hash_length` bits.
- **`hashing`** says how records are hashed. `xor_folds`, `project_salt` and `record_salt` are not used here, so they are `0` and `null`.
- **`linkage`** says how hashes are compared. `expected_overlap` is the predicted proportion of the smaller site's records that will be linked.
- The weights, **`hash_length`**, **`fill_ratio`** and **`threshold`** are just example values here.
- **`tables`** describes each clinical table the sites send. Each site's table must have the columns listed under `columns`, plus the primary key. Any other column is ignored.
  - **`keep`** says which rows belong in the study: here, periods with both a start and an end date.
  - **`censor`** lists columns that each site empties before anything leaves the site. `observation_period_id` is a site's own number, meaningless anywhere else.
  - **`columns`** tells the merge agent how to combine a person's rows from different sites. The merged period covers every site's: the earliest start date and the latest end date. `period_type_concept_id` comes from the same row as the end date. `observation_period_id` is dropped from the merged table. The order of the rules sets the order of the merged table's columns.
- **`site_priority`** lists the sites in the order that breaks ties when the merge agent merges a person's rows.

In `coordinator`, run:

```text
pprl init
```

Because the folder holds `project.yml` and no invitation, `init` makes it the coordinator's workspace for a new project.

## Step 2. Coordinator: writes the invitations

> **Guide:** coordinator guide, step D.

In `coordinator`, run:

```text
pprl invite
```

`invite` writes each role's invitation: `coordinator/outbox/site_a/site_a.invitation.pprl`, `coordinator/outbox/site_b/site_b.invitation.pprl`, `coordinator/outbox/link/link.invitation.pprl`, `coordinator/outbox/merge/merge.invitation.pprl` and `coordinator/outbox/recipient/recipient.invitation.pprl`. An invitation holds only the project, the role it is for, and the coordinator's public signing key, which is all a role needs to make its workspace and its key pair, and to check its bundle's signature. It reads only the project's name, pprl version, output and people from `project.yml`, so the other settings can still change until the bundles are written.

Files that should be transferred are written to a workspace's `outbox/`.

## Step 3. Coordinator: writes the guides

> **Guide:** coordinator guide, step D.

Each role follows a guide written for this project, covering what to install, which files to export or expect, which commands to run, and what to send to whom. The guides are generated from `project.yml`.

In `coordinator`, run:

```text
pprl guides
```

`guides` writes a guide for each other role next to its invitation, such as `coordinator/outbox/site_a/site_a.guide.pdf`.

## Step 4. Transfer: coordinator → every role

> **Guide:** coordinator guide, step E; site guide, step C; link guide, step C; merge guide, step C; recipient guide, step C.

The coordinator sends each role the invitation and the guide in their corresponding outbox subfolder. Each role saves them in a new, empty folder.

From `build/walkthrough`, run:

```text
mkdir site_a
mkdir site_b
mkdir link
mkdir merge
mkdir recipient
cp coordinator/outbox/site_a/* site_a/
cp coordinator/outbox/site_b/* site_b/
cp coordinator/outbox/link/* link/
cp coordinator/outbox/merge/* merge/
cp coordinator/outbox/recipient/* recipient/
```

## Step 5. Site participants, link agent, merge agent and recipient: create the workspaces

> **Guide:** site guide, step C; link guide, step C; merge guide, step C; recipient guide, step C.

In `site_a`, run:

```text
pprl init
```

In `site_b`, run:

```text
pprl init
```

In `link`, run:

```text
pprl init
```

In `merge`, run:

```text
pprl init
```

In `recipient`, run:

```text
pprl init
```

`init` reads the role, and a site's name, from the invitation, makes the folder a workspace, and lists the files it created. In every workspace, among them is a key pair:

- `site_a/site_a.private_key.pprl`: the private key
- `site_a/outbox/coordinator/site_a.public_key.pprl`: the public key, to send to the coordinator

The link agent, the merge agent and the recipient each get a key pair named after their role, such as `link/link.private_key.pprl`. The merge agent's also holds a signing key, with which it signs the merged dataset. Each role uses its own workspace throughout the whole project.

## Step 6. Transfer: every role → coordinator

> **Guide:** site guide, step D; link guide, step D; merge guide, step D; recipient guide, step D; coordinator guide, step F.

The public keys let participants lock files so that only one role can open them. Each role sends its public key to the coordinator by encrypted email.

From `build/walkthrough`, run:

```text
cp site_a/outbox/coordinator/site_a.public_key.pprl coordinator/
cp site_b/outbox/coordinator/site_b.public_key.pprl coordinator/
cp link/outbox/coordinator/link.public_key.pprl coordinator/
cp merge/outbox/coordinator/merge.public_key.pprl coordinator/
cp recipient/outbox/coordinator/recipient.public_key.pprl coordinator/
```

## Step 7. Coordinator: writes the bundles

> **Guide:** coordinator guide, step F.

While the public keys come in, the coordinator can try the project's settings on synthetic patient data, described in `synth.yml`. Here, the same data also stands in for what each site would export.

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

So each site has 1,000 patients, of whom only 100 are at the other site too. Some names get a simulated typo. The fixed `seed` means you get the same people every time.

In your clone, run:

```text
make synth FILE=build/walkthrough/coordinator/synth.yml
```

Without make, run `uv run python -m tools.synth build/walkthrough/coordinator/synth.yml` instead.

In `coordinator`, run:

```text
pprl bundles
```

- `synth` is a developer tool, not part of pprl. It reads `synth.yml` and, beside it, writes a folder for each site: `coordinator/synth/site_a/` and `coordinator/synth/site_b/`. Each holds the site's patient file, `patients.csv`, and the site's OMOP tables, in `OMOP/`. They stand in for each site's exports. This project uses only `OMOP/observation_period.csv`; leave the other tables where they are. A person shared by both sites has the same `person_id` at both, which would not apply to a real project. Here, it lets you check the linkage against the truth.
- `bundles` needs the public key of every site, both agents and the recipient. It writes each role's bundle: `coordinator/outbox/site_a/site_a.bundle.pprl`, `coordinator/outbox/site_b/site_b.bundle.pprl`, `coordinator/outbox/link/link.bundle.pprl`, `coordinator/outbox/merge/merge.bundle.pprl` and `coordinator/outbox/recipient/recipient.bundle.pprl`. Each holds only the settings its role needs, and the keys it needs:
  - Each site's bundle holds the project's single secret, locked to that site's public key, with the link agent's and the merge agent's public keys beside it. The sites lock their hashes and tables to those keys.
  - The merge agent's bundle holds the recipient's public key, to lock the merged dataset to.
  - The recipient's bundle holds the merge agent's public signing key, to check the merged dataset's signature with.

`bundles` keeps no copy of the secret, so only each site can unlock it from that site's bundle.

## Step 8. Transfer: coordinator → every role

> **Guide:** coordinator guide, step F; site guide, step D; link guide, step D; merge guide, step D; recipient guide, step D.

The coordinator sends each role its bundle by encrypted email. Each role saves it in its workspace. From `build/walkthrough`, run:

```text
cp coordinator/outbox/site_a/site_a.bundle.pprl site_a/
cp coordinator/outbox/site_b/site_b.bundle.pprl site_b/
cp coordinator/outbox/link/link.bundle.pprl link/
cp coordinator/outbox/merge/merge.bundle.pprl merge/
cp coordinator/outbox/recipient/recipient.bundle.pprl recipient/
```

## Step 9. Site participants: export the tables

> **Guide:** site guide, step E.

Each site participant prepares the clinical tables according to the guide. The site participant saves each table in the workspace's `tables` folder. Here, the synthetic files from step 7 stand in for the exports.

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

- It checks that each table has the columns the bundle names, and that no two rows share a primary key.
- It checks that `merge` will be able to compare the values it needs to. Here, the start and end dates must be dates written yyyy-mm-dd, or empty.
- It keeps only the rows the project's `keep` rules allow, and reports how many rows each rule left out. Here, it keeps all 1,000 rows at each site: every synthetic period has both dates.
- It empties the censored column, `observation_period_id`.
- It writes the kept rows to `site_a.selected.pprl` (or site_b's).

The patients with a kept row are the study's patients.

## Step 11. Site participants: export the patient files

> **Guide:** site guide, step G.

Each site participant exports the patient file, with the identifying details the guide asks for, to the workspace as `patients.csv`.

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

`clean` checks the patient file:

- It reports any issue it detects (invalid encoding, repeated id, or misformatted column).
- It leaves out patients who aren't included in the study.
- It warns of each patient in the study who can't be linked: one with no row in the file, no identifying values, or no value in a field that `project.yml` marks `required: true` (here, none). Their rows in the tables are still kept. Where the records hold what's missing, the site corrects its export, deletes `site_a.clean.pprl`, and runs `pprl clean` again.
- It replaces each `person_id` with a `study_id`.
- It writes `site_a.clean.pprl` (or site_b's), holding the rows ready to hash, the table pairing each `person_id` with its `study_id`, and the patients who can't be linked.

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

`hash` unlocks the secret with the site's private key, and writes `outbox/link/site_a.hashes.pprl` (or site_b's): each of the 1,000 records' `study_id` and its hash, and nothing else. The file is locked to the link agent's public key, from the site's secret file, so only the link agent can open it.

All of the files these steps write are pprl files. To see what one holds, run `pprl inspect` on it.

## Step 14. Transfer: site participants → link agent

> **Guide:** site guide, step J; link guide, step E.

Each site participant sends the hashes to the link agent through their secure channel. The site's tables will not be used until step 17.

From `build/walkthrough`, run:

```text
cp site_a/outbox/link/site_a.hashes.pprl link/
cp site_b/outbox/link/site_b.hashes.pprl link/
```

## Step 15. Link agent: links

> **Guide:** link guide, step E.

In `link`, run:

```text
pprl link
```

`link` unlocks each site's hashes with the link agent's private key, compares them, and writes a linkage file for each site, `outbox/site_a/site_a.linkage.pprl` and `outbox/site_b/site_b.linkage.pprl`. Each gives every one of its site's 1,000 `study_id`s a random group id. It links 100 pairs, one record from each site: the two records of a pair share a group id, and every other record has one of its own. Then it deletes the hash files. To see what site_a's linkage file holds, and which hash files it was made from, run `pprl inspect outbox/site_a/site_a.linkage.pprl`.

`link` also writes the linkage summary to the link agent's log, and only there: the same-secret check, the count of linked records for each pair of sites, the best scores, the estimate of false pairs, the expected overlap, any findings, such as a pair of sites that linked no records, and a histogram of best scores. It holds counts only. The link agent can act on none of it, so `link` doesn't show it: the coordinator reads it in the link agent's receipt (step 27).

Now open `link/link.log`. It holds every run in this workspace since `init`, line for line as the terminal showed it, with two differences:

- the folder's name, and anything else you typed, are written as `<withheld>`
- technical details, marked `[INFO]`, help the coordinator find what went wrong if there's a problem

## Step 16. Transfer: link agent → site participants

> **Guide:** link guide, step F; site guide, step K.

The link agent sends each site participant the site's linkage file through their secure channel, and nothing else.

From `build/walkthrough`, run:

```text
cp link/outbox/site_a/site_a.linkage.pprl site_a/
cp link/outbox/site_b/site_b.linkage.pprl site_b/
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

`pack` checks that the linkage file was linked from the hashes the site sent, still in `outbox/link/`. It re-checks the rows `select` kept against the project's rules, and writes them to `outbox/merge/site_a.tables.pprl` (or site_b's), with each `person_id` replaced by a person key. The person key is made with the project's secret from the group id that the linkage file gives the patient's `study_id`, so a linked person's rows have the same person key at both sites. Neither the site's own ids, nor its `study_id`s, nor the group ids leave the site, so the merge agent can't join its rows to the link agent's results. The file is locked to the merge agent's public key, from the site's secret file, so only the merge agent can open it.

## Step 18. Transfer: site participants → merge agent

> **Guide:** site guide, step M; merge guide, step E.

Each site participant sends the tables to the merge agent through their secure channel. From `build/walkthrough`, run:

```text
cp site_a/outbox/merge/site_a.tables.pprl merge/
cp site_b/outbox/merge/site_b.tables.pprl merge/
```

## Step 19. Merge agent: merges

> **Guide:** merge guide, step E.

Once every site's tables are in, the merge agent merges them. In `merge`, run:

```text
pprl merge
```

First, `merge` checks that every site's tables were packed with linkage files from the same run of `link`, and unlocks them with the merge agent's private key. Then it writes `outbox/recipient/merged.pprl`, the merged dataset, locked to the recipient's public key, from its bundle, and signed with the merge agent's signing key. Its table, `observation_period`, has one row per person:

- Each person gets a new `person_id`, a random shuffle of 1 to the number of people, so neither the sites' ids nor the person keys remain.
- The 100 linked people each get a single row, combining their two sites' periods.
- The 1,800 records that linked to no other (each site's 900 unshared people) each have a person key of their own, and become a person of their own.
- In all, 2,000 site rows become 1,900 merged rows.

`merge` also reports, for each column, how many merged rows had different values at the two sites. Here, there are none. With no clinical events, `synth` gives each person a single one-day period, on their date of birth, at both sites. So the earliest-start and latest-end rules have nothing to choose between. It's a useful check, though: every linked pair agreeing on a date of birth is more evidence that the links are true matches.

## Step 20. Transfer: merge agent → recipient

> **Guide:** merge guide, step F; recipient guide, step E.

The merge agent sends the recipient the merged dataset through their secure channel. From `build/walkthrough`, run:

```text
cp merge/outbox/recipient/merged.pprl recipient/
```

## Step 21. Recipient: unpacks the merged dataset

> **Guide:** recipient guide, step E.

In `recipient`, run:

```text
pprl unpack
```

`unpack` first checks the merged file's signature with the merge agent's public signing key, from its bundle. A file that the merge agent didn't sign, or that has changed since, is refused before anything is unlocked. Then it unlocks the file with the recipient's private key, and writes the folder `recipient/merged/`, with one CSV file for each table: here, `merged/observation_period.csv`, with the 1,900 merged rows.

## Step 22. Recipient: stores the merged dataset

> **Guide:** recipient guide, step F.

In a real project, the recipient now moves `merged/` to the storage the organization has approved for the merged dataset, before opening any file in it. Here, the data is made up, so open `merged/observation_period.csv` where it is. The recipient's `pprl destroy`, in step 25, deletes it.

## Step 23. Transfer: recipient → coordinator

> **Guide:** recipient guide, step F; coordinator guide, step G.

The recipient tells the coordinator, by encrypted email, that the merged dataset is stored. There is no file to copy; in a real project, it's a message.

## Step 24. Transfer: coordinator → every role

> **Guide:** coordinator guide, step G; site guide, step N; link guide, step G; merge guide, step G; recipient guide, step G.

Once the recipient says that the merged dataset is stored, the coordinator signals everyone to wrap up: the project's transfers are complete, and the workspaces may be destroyed.

## Step 25. Site participants, link agent, merge agent and recipient: destroy the workspaces

> **Guide:** site guide, step N; link guide, step G; merge guide, step G; recipient guide, step G.

In `site_a`, run:

```text
pprl destroy
```

In `site_b`, run:

```text
pprl destroy
```

In `link`, run:

```text
pprl destroy
```

In `merge`, run:

```text
pprl destroy
```

In `recipient`, run:

```text
pprl destroy
```

This deletes every file in each workspace. Each workspace keeps only its receipt, in `outbox/coordinator/`.

## Step 26. Transfer: every role → coordinator

> **Guide:** site guide, step N; link guide, step G; merge guide, step G; recipient guide, step G; coordinator guide, step G.

Each site participant, the link agent, the merge agent and the recipient send their receipts to the coordinator by encrypted email. From `build/walkthrough`, run:

```text
cp site_a/outbox/coordinator/site_a.receipt.txt coordinator/
cp site_b/outbox/coordinator/site_b.receipt.txt coordinator/
cp link/outbox/coordinator/link.receipt.txt coordinator/
cp merge/outbox/coordinator/merge.receipt.txt coordinator/
cp recipient/outbox/coordinator/recipient.receipt.txt coordinator/
```

## Step 27. Coordinator: reads the linkage summary

> **Guide:** coordinator guide, step G.

The coordinator reviews the receipts for any issues. The link agent's receipt includes a summary of the linkage quality.

## Step 28. Coordinator: destroys the workspace

> **Guide:** coordinator guide, step G.

With every receipt read, the coordinator destroys the coordinator workspace.

In `coordinator`, run:

```text
pprl destroy
```

This deletes the receipts the coordinator received, along with everything else, and leaves only the coordinator's receipt, `coordinator/outbox/coordinator/coordinator.receipt.txt`.

Every workspace now holds only its receipt. In a real project, the only copy of the data left is the recipient's merged dataset. Here, you can delete `build/walkthrough/` when you're done.
