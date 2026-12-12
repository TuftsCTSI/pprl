You are *the recipient* of $project: you receive the merged dataset of its sites, $sites, from the merge agent, unpack it, and move it to storage approved for it. You never see a name, nor any site's hashes or tables.

$part_transfers

$part_install

== #step[$step_workspace.] Create your workspace$pprl_workspace

$contact_name sends you your invitation, $invitation, and this guide by encrypted email.

$part_workspace

Put the invitation in the folder, open a terminal there, and run:

#cmd($init)

Check that it shows your role. Open a terminal in your workspace for every step below.

#note[If you ever receive a file meant for another role, such as a site's bundle, hashes or tables, do not open it: delete it, and tell $contact_name.]

== #step[$step_bundle.] Exchange your public key for your bundle$pprl_bundle

+ Send $key_out, your public key, to $contact by encrypted email.
+ Once every role's key is in, $contact_name sends you your bundle, $bundle, by encrypted email: it holds the merge agent's public signing key, locked to your key. Save it in your workspace under that name, without opening it.

Never send or copy your private key, $private_key: it unlocks the merged dataset.

== #step[$step_unpack.] Unpack the merged dataset$pprl_unpack

The merge agent, $contact_merge, sends you the merged dataset, $merged, over a secure channel. Save it in your workspace under that name, without opening it. Then run:

#cmd("pprl unpack")

pprl writes the $merged_folder folder, with each table as a CSV file:

$merged_tables
$id holds each person's new id, the same in every table. Then delete $merged from the channel, including the service's own trash and version history.

== #step[$step_store.] Store the merged dataset$pprl_store

Move the $merged_folder folder from your workspace to the storage approved for the project's merged dataset. Then tell $contact by encrypted email that the merged dataset is stored.

== #step[$step_end.] At the end of the project$pprl_end

*Do not run #ic($destroy) until $contact_name tells you that the project's transfers are complete.* Check first that the merged dataset is in its approved storage: #ic($destroy) deletes every copy in your workspace. Then delete every copy outside your workspace and its approved storage of a file you sent or received, emptying deleted items:

- the merged dataset file;
- your invitation and your bundle;
- any in your downloads folder or in messages.

Then, in your workspace, run:

$part_destroy

Send your receipt to $contact_name by encrypted email. You may then delete the folder.

$part_uninstall

$part_questions
