# Security notes

Document reads resolve against the configured storage root and reject any path that escapes it, including parent segments, absolute paths and platform separators.

Rendered comments pass through HTML escaping before they reach the page.
