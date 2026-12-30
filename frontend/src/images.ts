export type Photo = {
  image_id: string;
  category_id: number;
  imported_at: string;
  source_url: string;
  trashed: boolean;
  analysis_text: string;
  analysis_status: string;
  analysis_error: string;
  palette: string[];
  tag_ids: string[];
};

export const photo = (p: Photo) => "/api/image/" + p.image_id;
