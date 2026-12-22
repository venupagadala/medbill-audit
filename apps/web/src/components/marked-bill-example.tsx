const LINES = [
  { description: "Emergency visit, complex", charge: "$1,170.00" },
  { description: "Chest image, two views", charge: "$140.00", marked: true },
  { description: "Chest image, two views", charge: "$140.00", marked: true },
  { description: "Medical supplies", charge: "$85.00" },
];

/** Shows what the result looks like: marked lines and a note about them. */
export function MarkedBillExample() {
  return (
    <figure>
      <div className="paper px-3 py-5 sm:px-6">
        <table className="w-full text-left">
          <caption className="sr-only">Example lines from a fictional bill</caption>
          <thead>
            <tr>
              <th scope="col" className="py-2 pl-10 font-semibold">
                Description
              </th>
              <th scope="col" className="py-2 pr-3 text-right font-semibold">
                Charge
              </th>
            </tr>
          </thead>
          <tbody>
            {LINES.map((line, index) => (
              <tr key={index} className={line.marked ? "example-mark" : undefined}>
                <td className="relative py-2 pl-10">
                  {line.marked && (
                    <span className="badge absolute top-2.5 left-2 size-5">
                      1<span className="sr-only">, marked:</span>
                    </span>
                  )}
                  {line.description}
                </td>
                <td className="py-2 pr-3 text-right tabular-nums">{line.charge}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <figcaption className="mt-4 flex gap-3 px-3 sm:px-6">
        <span className="badge mt-0.5 size-5 shrink-0" aria-hidden="true">
          1
        </span>
        <span>
          <strong className="font-semibold">Possible duplicate charge.</strong> The
          same image is listed twice at the same time. Ask whether it was taken
          twice.
        </span>
      </figcaption>
    </figure>
  );
}
