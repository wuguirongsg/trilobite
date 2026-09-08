import { useT } from "../i18n";
import { useUiStore } from "../stores/uiStore";
import KnowledgeLibraryBrowser from "./KnowledgeLibraryBrowser";
import ResourceBrowser from "./ResourceBrowser";
import DatabasePage from "./DatabasePage";

export default function GalleryView() {
  const t = useT();
  const { gallerySection, setGallerySection } = useUiStore();

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="max-w-[1120px] mx-auto px-8 py-10">
        <div className="flex flex-wrap items-end justify-between gap-4 mb-8">
          <div>
            <h1 className="text-2xl font-semibold text-on-surface">
              {t("gallery.title")}
            </h1>
            <p className="text-xs text-on-surface-variant/50 mt-1">
              {gallerySection === "knowledge"
                ? t("gallery.knowledge_count_hint")
                : gallerySection === "databases"
                  ? t("gallery.databases_count_hint")
                  : t("gallery.resources_count_hint")}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center rounded-lg border border-outline-variant/50 bg-surface-container-lowest p-0.5">
              <button
                type="button"
                onClick={() => setGallerySection("resources")}
                className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                  gallerySection === "resources"
                    ? "bg-on-surface text-background"
                    : "text-on-surface-variant hover:text-on-surface hover:bg-surface-container"
                }`}
              >
                {t("gallery.section_resources")}
              </button>
              <button
                type="button"
                onClick={() => setGallerySection("knowledge")}
                className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                  gallerySection === "knowledge"
                    ? "bg-on-surface text-background"
                    : "text-on-surface-variant hover:text-on-surface hover:bg-surface-container"
                }`}
              >
                {t("gallery.section_knowledge")}
              </button>
              <button
                type="button"
                onClick={() => setGallerySection("databases")}
                className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                  gallerySection === "databases"
                    ? "bg-on-surface text-background"
                    : "text-on-surface-variant hover:text-on-surface hover:bg-surface-container"
                }`}
              >
                {t("gallery.section_databases")}
              </button>
            </div>
          </div>
        </div>

        {gallerySection === "knowledge" ? (
          <KnowledgeLibraryBrowser />
        ) : gallerySection === "databases" ? (
          <DatabasePage />
        ) : (
          <ResourceBrowser />
        )}
      </div>
    </div>
  );
}
