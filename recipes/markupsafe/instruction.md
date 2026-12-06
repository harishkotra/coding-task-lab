# Join text and existing markup

Export `markupsafe.join_escaped(separator, values)`. The function accepts a string or `Markup` separator and any iterable of strings or `Markup` values. It returns a `Markup` result.

- Escape ordinary text, including the separator, using the existing `escape` behavior.
- Preserve text already supplied as `Markup`, in both the separator and the values. Do not escape it a second time.
- Keep the order, place the separator only between values, and return empty `Markup` for an empty iterable.
- Accept single-use iterables and leave all existing APIs unchanged.
