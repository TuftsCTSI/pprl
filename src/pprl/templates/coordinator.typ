You are *the coordinator* of $project: you choose its settings, and write and send every role's invitation, guide and bundle. This guide stays in your workspace, and is never sent.

#note[Each role is held by a different person: the site participants, the link agent, the merge agent and the recipient. The link agent sees the sites' hashes, and the merge agent their tables: neither holds the project's secret.]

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

== #step[$step_invitations.] The invitations and the guides$pprl_invitations

Write every invitation:

#cmd($invitations)

An invitation says only whose workspace it makes, so the other settings may still change. Write $deployment_file beside $project_file: whom each role writes to. Then write every guide:

#cmd($guides)

The guides name each table and its columns, and the fields of each site's patient file, so settle those first. Read each role's guide, in its folder in $outbox, before you send it.

== #step[$step_send_invitations.] Send the invitations and guides$pprl_send_invitations

Send the $outbox files to each role by encrypted email:

#table(
  columns: 3,
  table.header([To], [Contact], [Files]),
$invitation_sends
)

== #step[$step_bundles.] The bundles$pprl_bundles

While the roles install pprl and create their workspaces, choose the fields' weights, the hash length, the fill ratio and the threshold on synthetic data, with #ic($synth) and #ic($sweep).

Each site participant, the link agent, the merge agent and the recipient sends you a public key by encrypted email. Accept each only from the contact you already know for that role: pprl has no other check of whose it is. Save each in your workspace as $keys. Once every key is saved and the settings are final, run:

#cmd($bundles)

It makes a new secret, and writes every role's bundle, each locked to its owner's public key, so that only its owner can open it. Send each bundle by encrypted email:

#table(
  columns: 3,
  table.header([To], [Contact], [File]),
$bundle_sends
)

A site's bundle holds the fields' weights, so it goes to that site's participant only. To change a setting before any role has run a command with its bundle, delete the earlier bundles in $outbox, and run #ic($bundles) again: the keys you saved still serve, and each role saves the new bundle in place of the old one.

== #step[$step_end.] At the end of the project$pprl_end

When the recipient tells you that the merged dataset is stored, tell every site participant, both agents and the recipient that the project's transfers are complete, and that the workspaces may be destroyed. Each destroys its workspace and sends you its receipt. Save each receipt in your workspace, under the name it came with. Then write the final report:

#cmd($report)

It writes $report_file from the receipts you saved and your workspace's log: what each step counted, and when it finished, for readers inside and outside your organization. It shows no count from 1 to 10, nor any count that would give one away. A receipt that never arrives doesn't stop it: the report says which receipts it used, and which were not received. No one waits on you to read it, and #ic($destroy_command) keeps it, so share it from there once the workspace is destroyed.

Delete any copy of the invitations, guides and bundles you sent. Each agent deletes its channels. Then, in your workspace, run:

$part_destroy

$part_uninstall

== Questions

Welcome every question a role writes to you with, however small, and when pprl's message doesn't settle a problem, the role sends you the workspace's log by encrypted email.
