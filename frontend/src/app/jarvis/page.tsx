import { redirect } from "next/navigation";

/** Legacy route retained for bookmarked links; the product now lives at /pamasmma. */
export default function LegacyJarvisRoute() {
  redirect("/pamasmma");
}
