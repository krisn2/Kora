import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, File, FileText, Link as LinkIcon, Loader as Loader2, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { appFetch } from "../../lib/user-session";
import { PageHeader } from "../../components/shell/page-header";
import { EmptyState } from "../../components/shell/empty-state";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { formatDate } from "../../lib/format";

type KnowledgeDocument = {
  id: string;
  title: string;
  source_type: "text" | "url" | "pdf";
  source_url: string | null;
  status: string;
  chunk_count: number;
  created_at: string;
};

const SOURCE_TABS = [
  { key: "text", label: "Paste text", icon: FileText },
  { key: "url", label: "From URL", icon: LinkIcon },
  { key: "pdf", label: "Upload PDF", icon: File },
] as const;

export function UserKnowledgeBasePage() {
  const queryClient = useQueryClient();
  const [sourceType, setSourceType] = useState<"text" | "url" | "pdf">("text");
  const [title, setTitle] = useState("");
  const [textContent, setTextContent] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [pdfFile, setPdfFile] = useState<File | null>(null);

  const docs = useQuery({
    queryKey: ["app-knowledge-base"],
    queryFn: async () => {
      const res = await appFetch("/api/app/knowledge-base");
      if (!res.ok) throw new Error(`kb failed (${res.status})`);
      return (await res.json()) as { documents: KnowledgeDocument[] };
    },
  });

  const upload = useMutation({
    mutationFn: async () => {
      const fd = new FormData();
      fd.set("title", title.trim());
      fd.set("source_type", sourceType);
      if (sourceType === "text") fd.set("text_content", textContent);
      if (sourceType === "url") fd.set("source_url", sourceUrl.trim());
      if (sourceType === "pdf") {
        if (!pdfFile) throw new Error("Choose a PDF file first");
        fd.set("file", pdfFile);
      }
      const res = await appFetch("/api/app/knowledge-base", { method: "POST", body: fd });
      const data = (await res.json().catch(() => ({}))) as { detail?: string };
      if (!res.ok) throw new Error(data.detail ?? `Upload failed (${res.status})`);
      return data;
    },
    onSuccess: () => {
      toast.success("Knowledge document indexed");
      setTitle("");
      setTextContent("");
      setSourceUrl("");
      setPdfFile(null);
      void queryClient.invalidateQueries({ queryKey: ["app-knowledge-base"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Upload failed"),
  });

  const remove = useMutation({
    mutationFn: async (id: string) => {
      const res = await appFetch(`/api/app/knowledge-base/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (!res.ok) throw new Error("Delete failed");
    },
    onSuccess: () => {
      toast.success("Document removed");
      void queryClient.invalidateQueries({ queryKey: ["app-knowledge-base"] });
    },
  });

  const rows = docs.data?.documents ?? [];

  return (
    <div className="space-y-8 page-enter">
      <PageHeader
        title="Knowledge Base"
        description="Index company FAQs, SOPs, and service brochures so agents retrieve grounded facts mid-call."
      />

      <form
        onSubmit={(e) => {
          e.preventDefault();
          upload.mutate();
        }}
        className="card-kora p-6 space-y-4"
      >
        <div className="flex flex-wrap gap-2">
          {SOURCE_TABS.map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              type="button"
              onClick={() => setSourceType(key)}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium border ${
                sourceType === key
                  ? "border-primary bg-primary/10 text-primary"
                  : "border-border text-muted-foreground hover:text-foreground"
              }`}
            >
              <Icon className="size-3.5" />
              {label}
            </button>
          ))}
        </div>

        <div className="space-y-1.5">
          <Label>Title</Label>
          <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Service Pricing & SLA" required />
        </div>

        {sourceType === "text" && (
          <div className="space-y-1.5">
            <Label>Content</Label>
            <textarea
              rows={5}
              value={textContent}
              onChange={(e) => setTextContent(e.target.value)}
              placeholder="Paste company FAQs, pricing rules, or policies..."
              className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
              required
            />
          </div>
        )}

        {sourceType === "url" && (
          <div className="space-y-1.5">
            <Label>Public Webpage URL</Label>
            <Input
              type="url"
              value={sourceUrl}
              onChange={(e) => setSourceUrl(e.target.value)}
              placeholder="https://company.com/faq"
              required
            />
          </div>
        )}

        {sourceType === "pdf" && (
          <div className="space-y-1.5">
            <Label>PDF File</Label>
            <input
              type="file"
              accept="application/pdf"
              onChange={(e) => setPdfFile(e.target.files?.[0] ?? null)}
              className="block text-sm"
              required
            />
          </div>
        )}

        <Button type="submit" disabled={upload.isPending}>
          {upload.isPending && <Loader2 className="size-4 animate-spin mr-1.5" />}
          Index Document
        </Button>
      </form>

      {rows.length === 0 ? (
        <EmptyState
          title="No documents indexed"
          description="Add text, web URLs, or PDFs above to give voice agents grounded answers."
          icon={BookOpen}
        />
      ) : (
        <div className="card-kora divide-y divide-border">
          {rows.map((doc) => (
            <div key={doc.id} className="flex items-center justify-between px-5 py-3.5 text-sm">
              <div>
                <div className="font-medium">{doc.title}</div>
                <div className="text-xs text-muted-foreground">
                  {doc.source_type} · {doc.chunk_count} chunks · {doc.status} · {formatDate(doc.created_at)}
                </div>
              </div>
              <Button size="sm" variant="ghost" onClick={() => remove.mutate(doc.id)}>
                <Trash2 className="size-4 text-muted-foreground hover:text-destructive" />
              </Button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

