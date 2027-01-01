# File names

Names come from users. They are relative paths below the base folder, such as `notes/today.txt`.

- No operation reads, writes, lists or deletes anything outside the base folder. It raises `StoreError` instead and changes nothing.
- The same goes for links inside the base folder that lead out of it.
- Absolute names and names with a `..` part are never allowed, even if they end up inside the base folder.
- Two dots inside a name are fine: `v1..v2.txt` and `..draft` are valid names.
- Archives follow the same rules. If any member is not allowed, nothing is unpacked.
