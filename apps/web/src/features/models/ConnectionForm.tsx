// REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { describeError } from "../../lib/errors";
import { useConnectionMutations } from "./hooks";

const schema = z.object({
  provider: z.string().trim().min(1, "Enter a provider.").max(40),
  api_key: z.string().min(8, "A key has at least 8 characters.").max(512),
});
type Values = z.infer<typeof schema>;

/** Connection secrets are entered here only. The key is never stored in the browser and is cleared after submit. */
export function ConnectionForm() {
  const { create } = useConnectionMutations();
  const { register, handleSubmit, reset, formState: { errors } } = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { provider: "fake" } });
  return (
    <form className="mt-4 max-w-md space-y-3" noValidate onSubmit={handleSubmit(async (v) => {
      await create.mutateAsync(v).then(() => reset({ provider: v.provider, api_key: "" }), () => undefined);
    })}>
      <div>
        <Label htmlFor="provider">Provider</Label>
        <Input id="provider" list="model-providers" {...register("provider")} />
        <datalist id="model-providers">
          <option value="openrouter">OpenRouter</option>
          <option value="openai">OpenAI</option>
          <option value="anthropic">Anthropic</option>
          <option value="gemini">Google Gemini</option>
        </datalist>
        {errors.provider && <p role="alert" className="mt-1 text-sm text-danger">{errors.provider.message}</p>}
      </div>
      <div>
        <Label htmlFor="api-key">API key</Label>
        <Input id="api-key" type="password" autoComplete="off" {...register("api_key")} />
        {errors.api_key && <p role="alert" className="mt-1 text-sm text-danger">{errors.api_key.message}</p>}
      </div>
      {create.isError && <p role="alert" className="text-sm text-danger">{describeError(create.error)}</p>}
      <Button type="submit" disabled={create.isPending}>Add connection</Button>
    </form>
  );
}
