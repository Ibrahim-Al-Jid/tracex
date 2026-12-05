// Owner 2, B1: create a project from the projects screen.
import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { useLocation, useNavigate } from "react-router";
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
  const location = useLocation();
  const { register, handleSubmit, reset, setFocus, formState: { errors } } = useForm<Values>({ resolver: zodResolver(schema) });

  // The rail's "New Project" can be pressed again while this form is already open, and a mounted input ignores the
  // browser's own autoFocus, which only fires once. Each arrival at the form moves the cursor back to the field.
  useEffect(() => {
    if (autoFocus) setFocus("name");
  }, [autoFocus, location.key, setFocus]);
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
