export interface Project {
  id: string;
  name: string;
  operator: string;
  status: string; // Proposed | Permitted | Under Construction | Operational
  county: string;
  state: string;
  capacity_mw: number | null;
  building_sqft: number | null;
  parcel: string | null;
  permit_id: string | null;
  permit_date: string | null;
  source: string | null;
  source_url: string | null;
  lat: number | null;
  lng: number | null;
  summary: string;
}

export interface Aggregate {
  count: number;
  totalMw: number;
  statuses: Record<string, number>;
  operators: string[];
}
