You are *the link agent* of $project: you link the hashes of its sites, $sites, and send each site its linkage file. You never see a name, nor any site's tables.

$part_transfers

$part_install

== #step[$step_workspace.] Create your workspace$pprl_workspace

$contact_name sends you your invitation, $invitation, and this guide by encrypted email.

$part_workspace

Put the invitation in the folder, open a terminal there, and run:

#cmd($init)

Check that it shows your role. You use this one workspace for linking: open a terminal in it for every step below.

#note[If you ever receive a file meant for another role, such as a site's bundle or tables, or the merged dataset, do not open it: delete it, and tell $contact_name.]

== #step[$step_bundle.] Exchange your public key for your bundle$pprl_bundle

+ Send $key_out, your public key, to $contact by encrypted email.
+ Once every role's key is in, $contact_name sends you your bundle, $bundle, by encrypted email: your settings for linking, and each site's public key, locked to your key. Save it in your workspace under that name, without opening it.

== #step[$step_link.] Link the sites' hashes$pprl_link

Each site participant sends you the site's hashes over a secure channel. Save each in your workspace under the name it has, without opening or renaming it:

$hashes_received
Once every site's hashes are in, run:

#cmd("pprl link")

pprl writes each site's linkage file. Then it deletes the hash files from your workspace. Delete each from its channel too, including the service's own trash and version history.

== #step[$step_send_linkage.] Send the linkage files$pprl_send_linkage

Each linkage file is locked to its site's public key, so only that site can open it. Send each, as it is, to its site's participant, over a secure channel:

#table(
  columns: 3,
  table.header([To], [Contact], [File]),
$linkage_sends
)

Send nothing else.

Delete every copy of the hash files outside your workspace, emptying deleted items. Keep your workspace until the end of the project, so that a site can be sent its linkage file again.

== #step[$step_end.] At the end of the project$pprl_end

*Do not run #ic($destroy) until $contact_name tells you that the project's transfers are complete.* Then delete every copy outside your workspace of a file you sent or received, emptying deleted items:

- the hashes;
- the linkage files;
- your invitation and your bundle;
- any in your downloads folder or in messages.

Then, in your workspace, run:

$part_destroy

Send your receipt to $contact_name by encrypted email. You may then delete the folder. Delete each channel you set up, including the service's own trash and version history.

$part_uninstall

$part_questions
