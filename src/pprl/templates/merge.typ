You are *the merge agent* of $project: you merge the tables of its sites, $sites, into one dataset for the recipient, $contact_recipient. You never see a name, nor any hash.

$part_times

$part_transfers

$part_install

== #step[$step_workspace.] Create your workspace$pprl_workspace

$contact_name sends you your bundle, $bundle, and this guide by encrypted email. Create your workspace at any time before merging.

$part_workspace

Put the bundle in the folder, with any tables files you have, open a terminal there, and run:

#cmd($init)

Check that it shows your role. You use this one workspace for merging: open a terminal in it for every step below.

#note[If you ever receive a file meant for another role, such as a site's bundle, secret file or hashes, do not open it: delete it, and tell $contact_name.]

== #step[$step_keys.] Exchange keys$pprl_keys

+ Send $key_out, your public key, to $contact by encrypted email.
+ $contact_name sends back your key file, which holds the recipient's public key, by encrypted email, around $time_secrets. Save it in your workspace as $keys, without opening it.

== #step[$step_merge.] Merge the sites' tables$pprl_merge

Each site participant sends you the site's tables over a secure channel, around $time_pack. Save each in your workspace under the name it has, without opening or renaming it:

$tables_received
Only once every site's tables are in, run:

#cmd("pprl merge")

pprl writes the merged dataset, $merged_out, which only the recipient can open. It holds every table, as a CSV file:

$merged_tables
$id holds each person's new id, the same in every table. Then delete each site's tables from its channel, including the service's own trash and version history.

== #step[$step_send_merged.] Send the merged dataset$pprl_send_merged

Send $merged_out, as it is, to the recipient, $contact_recipient, over a secure channel. Send nothing else from your workspace, and never send the sites' tables on.

== #step[$step_end.] At the end of the project$pprl_end

*Do not run #ic($destroy) until $contact_name tells you that the project's transfers are complete.* Then delete every copy outside your workspace of a file you sent or received, emptying deleted items:

- the sites' tables;
- the merged dataset;
- your key file and your bundle;
- any in your downloads folder or in messages.

Then, in your workspace, run:

$part_destroy

Send your receipt to $contact_name by encrypted email. You may then delete the folder. Delete each channel you set up, including the service's own trash and version history.

$part_uninstall

$part_questions
