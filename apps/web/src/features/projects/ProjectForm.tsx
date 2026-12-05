// Owner 2, B1: create a project from the projects screen.
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router";
import { z } from "zod";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { describeError } from "../../lib/errors";
import { useCreateProject } from "./hooks";

// Client validation is for feedback only. The server is authoritative.
const schema = z.object({ name: z.string().trim().min(1, "Enter a project name.").max(120, "Use at most 120 characters.") });
type Values = z.infer<typeof schema>;

export function ProjectForm({ autoFocus = false }: { autoFocus?: boolean } = {}) {
  const create = useCreateProject();
  const navigate = useNavigate();
  const { register, handleSubmit, reset, formState: { errors } } = useForm<Values>({ resolver: zodResolver(schema) });
  return (
    <form
      className="mt-4"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        // A new project has nothing to show on the list yet, so the form hands the user to its workspace (TRX-02).
        const created = await create.mutateAsync(v.name).catch(() => null);
        if (created === null) return;
        reset();
        navigate(`/projects/${created.id}/overview`);
      })}
    >
      <Label htmlFor="project-name">Project name</Label>
      <Input
        id="project-name"
        autoFocus={autoFocus}
        placeholder="acme-api"
        aria-invalid={errors.name ? true : undefined}
        aria-describedby={errors.name ? "project-name-error" : "project-name-hint"}
        {...register("name")}
      />
      <p id="project-name-hint" className="mt-1.5 text-xs text-fg-subtle">A short name you will recognise later.</p>
      {errors.name && <p id="project-name-error" role="alert" className="mt-1 text-xs text-danger">{errors.name.message}</p>}
      {create.isError && <p role="alert" className="mt-1 text-xs text-danger">{describeError(create.error)}</p>}
      <Button type="submit" className="mt-3 w-full" disabled={create.isPending}>
        {create.isPending ? "Creating..." : "New Project"}
      </Button>
    </form>
  );
}
