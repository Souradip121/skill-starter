# How to fix each kind of broken link

## missing

1. Search the project for a file with the same name (for example `find . -name "hero.png"` or your editor's file search).
2. One match: point the link at it, with a path relative to the Markdown file that holds the link.
3. Several matches: pick the one in the same folder tree as the Markdown file, and say which you picked.
4. No match: the file was deleted or never added. Ask the user whether to remove the link or add the file. Don't invent a file.

## case mismatch

The file exists but with different upper or lower case (`Hero.png` vs `hero.png`). Change the link to the file's real case. Don't rename the file: other links may already use its name.

## points outside the project

The link climbs out of the project with `../`. It will break for everyone who clones the repo. Copy the file into the project only if the user agrees; otherwise link to it by its web URL.

## Folder links

A link to a folder is fine when the folder exists. Don't switch it to the folder's README unless the user asks.
