You are *the coordinator* of $project: you choose its settings, and write and send every role's bundle and guide. This guide stays in your workspace, and is never sent.

#note[Each role is held by a different person: the site participants, the link agent, the merge agent and the recipient. The link agent sees the sites' hashes, and the merge agent their tables: neither holds the project's secret.]

$part_times

$part_transfers

== Before the project: the channels

Ask the link agent, $contact_link, to set up a secure channel with each site participant, and the merge agent, $contact_merge, to set up one with each site participant and one with the recipient, $contact_recipient. Participants should verify that they have access.

$part_install

== #step[$step_workspace.] Your workspace and the project's settings$pprl_workspace

$part_workspace

In it, write $project_file, the project's settings: its sites, each site's id column, the fields to hash and their weights, the threshold, and how each table is merged. List first the site whose records for the study's tables are the most complete and current (then the enrolling site, then the one with the most patients), and note why beside it: the order of the sites breaks every tie in the merge.

Then open a terminal in the folder, and run:

#cmd($init)

Open a terminal in your workspace for every step below.

== #step[$step_bundles.] The bundles and the guides$pprl_bundles

Choose the fields' weights, the hash length, the fill ratio and the threshold on synthetic data, with #ic($synth) and #ic($sweep). Then write every bundle:

#cmd($bundles)

Write $deployment_file beside $project_file: whom each role writes to, and the times. Then write every guide:

#cmd($guides)

Read each role's guide, in its folder in $outbox, before you send it.

== #step[$step_send_bundles.] Send the bundles and guides$pprl_send_bundles

Send the $outbox files to each role by encrypted email:

#table(
  columns: 3,
  table.header([To], [Contact], [Files]),
$sends
)

A site's bundle holds the fields' weights, so it goes to that site's participant only.

== #step[$step_secrets.] Send the secret and the key files$pprl_secrets

Each site participant, the link agent, the merge agent and the recipient sends you a public key by encrypted email. Accept each only from the contact you already know for that role: pprl has no other check of whose it is. Save each in your workspace as $keys, then run:

#cmd($secrets)

Check that it writes $secret_files, and the key files for the merge agent and the recipient, such as $merge_keys. Send each file by encrypted email:

#table(
  columns: 3,
  table.header([To], [Contact], [File]),
$secret_sends
)

== #step[$step_end.] At the end of the project$pprl_end

When the recipient tells you that the merged dataset is stored, around $time_unpack, tell every site participant, both agents and the recipient that the project's transfers are complete, and that the workspaces may be destroyed. Each destroys its workspace and sends you its receipt. Save each receipt in your workspace, and read it for any sign of a problem with pprl.

The link agent's receipt also holds the linkage summary, after the line "$linkage_summary", in its last run of link that ended with exit code 0. No one waits on you to read it. Check:

- each pair of sites: same secret, or not checked, and why;
- each pair's linked records, beside the expected overlap in $project_file;
- in the histogram of best scores, a clear gap at the threshold, with few near misses;
- an estimate of false pairs small enough for the study;
- each finding, and the count of groups whose combination of sites few groups share.

If something looks wrong, the project is reviewed.

Delete any copy of the bundles and guides you sent. Each agent deletes its channels. Then, in your workspace, run:

$part_destroy

$part_uninstall

== Questions

Welcome every question a role writes to you with, however small, and when pprl's message doesn't settle a problem, the role sends you the workspace's log by encrypted email.
