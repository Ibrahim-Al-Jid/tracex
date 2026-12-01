// REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { describeError } from "../../lib/errors";
import { useCreateProject } from "./hooks";

// Client validation is for feedback only. The server is authoritative.
const schema = z.object({ name: z.string().trim().min(1, "Enter a project name.").max(120, "Use at most 120 characters.") });
type Values = z.infer<typeof schema>;

export function ProjectForm() {
  const create = useCreateProject();
  const { register, handleSubmit, reset, formState: { errors } } = useForm<Values>({ resolver: zodResolver(schema) });
  return (
    <form
      className="mt-6 max-w-md"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        await create.mutateAsync(v.name).then(() => reset(), () => undefined);
      })}
    >
      <Label htmlFor="project-name">Project name</Label>
      <Input id="project-name" aria-invalid={errors.name ? true : undefined} aria-describedby="project-name-error" {...register("name")} />
      <p id="project-name-error" role={errors.name ? "alert" : undefined} className="mt-1 text-sm text-danger">{errors.name?.message}</p>
      {create.isError && <p role="alert" className="mt-1 text-sm text-danger">{describeError(create.error)}</p>}
      <Button type="submit" className="mt-3" disabled={create.isPending}>New Project</Button>
    </form>
  );
}
