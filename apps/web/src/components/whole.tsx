/** Dates, times, codes and amounts never break over two lines. */
export function whole(text: string) {
  return text.split(/(DEMO-\d+|\d{4}-\d\d-\d\d|\d\d:\d\d|\$[\d,]+\.\d\d)/).map((part, index) =>
    index % 2 ? (
      <span key={index} className="nb">
        {part}
      </span>
    ) : (
      part
    ),
  );
}
