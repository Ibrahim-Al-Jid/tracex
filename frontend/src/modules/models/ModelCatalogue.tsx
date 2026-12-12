import { useEffect, useId, useState } from "react";
import { Button } from "../../shared/ui/forms/button";
import { Label } from "../../shared/ui/forms/label";
import { describeDisplayError } from "../../shared/utilities/errors";
import { useAccount, useAccountMutations } from "../account";
import { useModelCatalogue } from "./hooks";
import { ErrorNotice } from "../../shared/ui/feedback/error-notice";

export function PreferredModelCatalogue({ connectionId }: { connectionId: string }) {
  const account = useAccount();
  const { defaultModel } = useAccountMutations();
  const saved = account.data?.default_model;
  const current = saved?.connection_id === connectionId ? saved.model_id : null;
  const [draft, setDraft] = useState<string | null>();
  const model = draft === undefined ? current : draft;

  return (
    <div className="mt-3 space-y-2">
      <ModelCatalogue connectionId={connectionId} label="Model"
        disabled={defaultModel.isPending} selection={{ value: model, onChange: setDraft }} />
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" disabled={!model || model === current || defaultModel.isPending}
          onClick={() => { if (model) defaultModel.mutate({ connection_id: connectionId, model_id: model }); }}>
          Set as account default
        </Button>
        {current !== null && (
          <Button type="button" size="sm" variant="ghost" disabled={defaultModel.isPending}
            onClick={() => defaultModel.mutate(null, { onSuccess: () => setDraft(undefined) })}>Clear default</Button>
        )}
        {model !== null && model === current && <span role="status" className="text-xs text-ok">Account default</span>}
      </div>
      {defaultModel.isError && <ErrorNotice className="text-xs" message={describeDisplayError(defaultModel.error)} />}
    </div>
  );
}

export function ModelCatalogue({
  connectionId, selection, disabled = false, label = "Model",
}: {
  connectionId: string;
  selection: { value: string | null; onChange: (model: string | null) => void };
  disabled?: boolean;
  label?: string;
}) {
  const models = useModelCatalogue(connectionId);
  const [freeOnly, setFreeOnly] = useState(false);
  const selectId = useId();
  const free = new Set(models.data?.free_items ?? []);
  const available = models.data?.items ?? [];
  const visible = freeOnly ? available.filter((model) => free.has(model)) : available;
  const { value, onChange } = selection;
  const missing = models.isSuccess && value != null && !visible.includes(value);
  useEffect(() => {
    if (missing) onChange(null);
  }, [missing, onChange]);

  return (
    <div className="space-y-2 text-xs">
      {models.isPending && <p role="status" className="text-fg-muted">Loading models…</p>}
      {models.isError && (
        <div>
          <ErrorNotice message={describeDisplayError(models.error)} />
          <Button type="button" variant="outline" size="sm" onClick={() => void models.refetch()}>Retry model list</Button>
        </div>
      )}
      {models.isSuccess && (
        <>
          <label className="flex items-center gap-2 text-fg-muted">
            <input type="checkbox" checked={freeOnly} disabled={disabled}
              onChange={(event) => {
                setFreeOnly(event.target.checked);
                if (event.target.checked && value && !free.has(value)) onChange(null);
              }} />
            Free models only
          </label>
          {visible.length === 0 && (
            <p className="text-fg-muted">
              {freeOnly ? "No free models are available for this connection." : "This connection has no available text models."}
            </p>
          )}
          <div>
            <Label htmlFor={selectId}>{label}</Label>
            <select id={selectId} value={missing ? "" : value ?? ""} disabled={disabled || visible.length === 0}
              onChange={(event) => onChange(event.target.value || null)}
              className="block h-8 w-full rounded-md border border-border-control bg-surface px-2 text-xs text-fg">
              <option value="">Choose a model</option>
              {visible.map((model) => <option key={model} value={model}>{model}{free.has(model) ? " · Free" : ""}</option>)}
            </select>
          </div>
        </>
      )}
    </div>
  );
}
