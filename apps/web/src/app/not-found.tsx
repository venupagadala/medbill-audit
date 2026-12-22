import Link from "next/link";
import { Message } from "@/components/message";

export default function NotFound() {
  return (
    <Message title="There is no page at this address">
      <p>The address may be incomplete or out of date.</p>
      <Link href="/" className="button">
        See the sample bills
      </Link>
    </Message>
  );
}
