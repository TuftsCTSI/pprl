You are *the $site participant* of $project: you run pprl for $site, one of its $site_count sites, $sites. No patient's details, and none of your own ids, leave your site.

$part_transfers

$part_install

== #step[$step_workspace.] Create your workspace$pprl_workspace

$contact_name sends you your invitation, $invitation, and this guide by encrypted email.

$part_workspace

Put the invitation in the folder, open a terminal there, and run:

#cmd($init)

Check that it shows your role and $site. Open a terminal in your workspace for every step below.

== #step[$step_bundle.] Exchange your public key for your bundle$pprl_bundle

+ Send $key_out, your public key, to $contact by encrypted email.
+ Once every role's key is in, $contact_name sends you your bundle, $bundle, by encrypted email: your settings, and the project's secret, locked to your key. Save it in your workspace under that name, without opening it, and never forward it.

Never send or copy your private key, $private_key: it unlocks the secret.

== #step[$step_export_tables.] Export your tables$pprl_export_tables

Save each table in your workspace's $tables_folder folder as CSV UTF-8 (in Excel, File > Save As > "CSV UTF-8"), keyed by your own ids, with an empty cell for each unknown value. Close each file once it is saved.

$site_tables

== #step[$step_select.] Select the study's rows$pprl_select

#cmd("pprl select")

pprl keeps the rows the project's rules keep, in $selected, which is never sent. Do what each warning says.

== #step[$step_export_patients.] Export your patient file$pprl_export_patients

Save one row for each patient, keyed by the same ids as your tables, in your workspace as $patients, as CSV UTF-8, and close it. It may hold more patients than the study's: pprl leaves out the rest. Use exactly these columns, named exactly so, with capitals as shown:

#table(
  columns: 2,
  table.header([Column], [What it holds]),
$patient_columns
)

Where your records split a column in two, such as first and last names, join them with a space.

== #step[$step_clean.] Clean your patient file$pprl_clean

#cmd("pprl clean")

pprl gives each of the study's patients a random study id, in $cleaned, which is never sent. It writes the rows it could not use to $set_aside, with each row's number, your id and the reason: open this file, and give it to your data team to fix the records. Do what each warning says.

== #step[$step_hash.] Hash your patients$pprl_hash

#cmd("pprl hash")

pprl writes $hashes_out. Check that it hashes every patient #ic("pprl clean") kept, and do what each warning says.

== #step[$step_send_hashes.] Send your hashes$pprl_send_hashes

Send $hashes_out, as it is, to the link agent, $contact_link, over a secure channel. Send nothing else. Never open it, and leave it in your $outbox folder: #ic("pprl pack") checks it.

Never run #ic("pprl clean") again: the study ids would no longer match your linkage file.

== #step[$step_wait_linkage.] Wait for your linkage file$pprl_wait_linkage

$contact_link sends you your linkage file, $linkage, over a secure channel. Save it in your workspace under that name, without opening it. Then delete it from the channel, including the service's own trash and version history.

== #step[$step_pack.] Pack your tables$pprl_pack

Once your linkage file is in your workspace, run:

#cmd("pprl pack")

pprl needs the linkage file to key each person's rows the same way at every site. It writes $tables_out. Do what each warning says.

== #step[$step_send_tables.] Send your tables$pprl_send_tables

Send $tables_out, as it is, to the merge agent, $contact_merge, over a secure channel. Send nothing else from your workspace, and leave every file in it as it is.

== #step[$step_end.] At the end of the project$pprl_end

*Do not run #ic($destroy) until $contact_name tells you that the project's transfers are complete.* Then delete every copy outside your workspace of a file you sent or received, emptying deleted items:

- your hashes and your tables;
- your invitation and your bundle;
- any in your downloads folder or in messages.

Then, in your workspace, run:

$part_destroy

Send your receipt to $contact_name by encrypted email. You may then delete the folder.

$part_uninstall

$part_questions
