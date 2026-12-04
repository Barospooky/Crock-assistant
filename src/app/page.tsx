import { auth } from "@/auth";
import { redirect } from "next/navigation";
import Workspace from "@/components/workspace";
export default async function Home() {
  const session = await auth();
  if (!session?.user?.id) redirect("/login");
  return <Workspace />;
}
