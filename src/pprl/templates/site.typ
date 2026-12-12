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

Save each table in $tables_folder as CSV UTF-8 (in Excel, File > Save As > "CSV UTF-8"), keyed by your own ids, with an empty cell for each unknown value, and close it:

$site_tables

== #step[$step_select.] Select the study's rows$pprl_select

#cmd("pprl select")

== #step[$step_export_patients.] Export your patient file$pprl_export_patients

Save $patients in your workspace as CSV UTF-8, one row for each patient in the study, keyed by the same ids as your tables, and close it. Use exactly these columns, with capitals as shown, and join any column your records split, such as first and last names, with a space:

#table(
  columns: 2,
  table.header([Column], [What it holds]),
$patient_columns
)

== #step[$step_clean.] Clean your patient file$pprl_clean

#cmd("pprl clean")

Give $set_aside to your data team to fix the records it lists.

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
