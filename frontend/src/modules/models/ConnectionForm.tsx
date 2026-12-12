// Owner 2, B4: create a model connection. The key is write-only and cleared after submit.
import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "../../shared/ui/forms/button";
import { Input } from "../../shared/ui/forms/input";
import { Label } from "../../shared/ui/forms/label";
import { describeDisplayError } from "../../shared/utilities/errors";
import { useConnectionMutations, useModelProviders } from "./hooks";
import { ErrorNotice } from "../../shared/ui/feedback/error-notice";

const schema = z.object({
  provider: z.string().trim().min(1, "Enter a provider.").max(40),
  api_key: z.string().min(8, "A key has at least 8 characters.").max(512),
});
type Values = z.infer<typeof schema>;

/** Connection secrets are entered here only. The key is never stored in the browser and is cleared after submit. */
export function ConnectionForm({ onReady }: { onReady?: (id: string) => void }) {
  const { create, verify } = useConnectionMutations();
  const providers = useModelProviders();
  const [saveError, setSaveError] = useState<string | null>(null);
  const offered = providers.data?.items ?? [];
  // The form starts empty: a default provider is a value nobody chose, and "fake" is not a provider a reader can use.
  const { register, handleSubmit, reset, formState: { errors } } = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { provider: "" } });
  return (
    <form className="mt-4 max-w-md space-y-3" noValidate onSubmit={handleSubmit(async (v) => {
      setSaveError(null);
      verify.reset();
      try {
        const saved = await create.mutateAsync(v);
        reset({ provider: v.provider, api_key: "" });
        create.reset();
        const result = await verify.mutateAsync(saved.id);
        if (result.status === "ready") onReady?.(saved.id);
      } catch (error) {
        setSaveError(describeDisplayError(error));
      } finally {
        create.reset();
      }
    })}>
      <div>
        <Label htmlFor="provider">Provider</Label>
        {/* A select of what this deployment serves, not a free-text field with a hardcoded list beside it. */}
        <select
          id="provider"
          className="h-9 w-full rounded-md border border-border-control bg-surface px-2 text-sm text-fg"
          disabled={providers.isPending || offered.length === 0}
          {...register("provider")}
        >
          <option value="">{providers.isPending ? "Loading providers…" : "Choose a provider"}</option>
          {offered.map((id) => (
            <option key={id} value={id}>{id}</option>
          ))}
        </select>
        {providers.isSuccess && offered.length === 0 && (
          <p className="mt-1 text-xs text-fg-subtle">
            This deployment accepts no model provider, so a connection cannot be added here.
          </p>
        )}
        {providers.isError && (
          <ErrorNotice
            className="mt-1 text-xs"
            message={`The provider list could not be read, so no provider can be chosen: ${describeDisplayError(providers.error)}`}
          />
        )}
        {errors.provider && <ErrorNotice className="mt-1 text-xs" message={errors.provider.message} />}
      </div>
      <div>
        <Label htmlFor="api-key">API key</Label>
        <Input id="api-key" type="password" autoComplete="off" aria-describedby="api-key-hint" {...register("api_key")} />
        <p id="api-key-hint" className="mt-1 text-xs text-fg-subtle">At least 8 characters. The key is never stored in this browser.</p>
        {errors.api_key && <ErrorNotice className="mt-1 text-xs" message={errors.api_key.message} />}
      </div>
      {saveError && <ErrorNotice className="text-xs" message={saveError} />}
      <Button type="submit" disabled={create.isPending || verify.isPending}>
        {verify.isPending ? "Verifying…" : "Add connection"}
      </Button>
    </form>
  );
}
