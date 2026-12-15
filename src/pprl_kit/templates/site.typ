You are *the $site participant* of $project: you run pprl for $site, one of its $site_count sites, $sites.

$part_process

$part_questions

$part_rules

$part_install

== #step[$step_workspace.] Create your workspace$pprl_workspace

$part_workspace

Save your invitation, $invitation, in the folder, open a terminal there, and run:

#cmd($init)

Run every later command in this folder.

== #step[$step_bundle.] Get your bundle$pprl_bundle

Send your public key, $key_out, to $contact by encrypted email. Save the bundle $contact_name sends back, $bundle, in your workspace.

== #step[$step_export_tables.] Export your tables$pprl_export_tables

Prepare a script that writes a CSV for each table below to $tables_folder in your workspace. These files are permanently deleted at the end of the project (step $step_end).

$site_tables

Leave an unknown value empty, except in a column that identifies a row.

== #step[$step_select.] Select the study's rows$pprl_select

#cmd("pprl select")

If it reports any critical issues, fix them in your script, then rerun your script and #ic("pprl select") until all are resolved.

== #step[$step_export_patients.] Export your patient file$pprl_export_patients

Prepare a script that writes $patients to your workspace, from the same records as your tables. This file is permanently deleted at the end of the project (step $step_end). It should contain the following columns:

#table(
  columns: 2,
  table.header([Column], [What it holds]),
$patient_columns
)

== #step[$step_clean.] Clean your patient file$pprl_clean

#cmd("pprl clean")

If it reports any critical issues, fix them in your script, delete $cleaned (if it was written), then rerun your script and #ic("pprl clean") until all are resolved.

== #step[$step_hash.] Hash your patients$pprl_hash

#cmd("pprl hash")

== #step[$step_send_hashes.] Send your hashes$pprl_send_hashes

Send $hashes_out to $contact_link over your secure channel, and keep it in $outbox. Don't run #ic("pprl clean") again.

== #step[$step_wait_linkage.] Save your linkage file$pprl_wait_linkage

Save the linkage file $contact_link sends, $linkage, in your workspace.

== #step[$step_pack.] Pack your tables$pprl_pack

#cmd("pprl pack")

== #step[$step_send_tables.] Send your tables$pprl_send_tables

Send $tables_out to $contact_merge over your secure channel.

== #step[$step_end.] At the end of the project$pprl_end

When $contact_name says that the process is complete, delete any files you shared or received, then run:

$part_destroy

Send your receipt to $contact_name by encrypted email.

$part_uninstall
