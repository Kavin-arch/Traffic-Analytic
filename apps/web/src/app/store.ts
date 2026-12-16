import { create } from "zustand";

type DashboardState = { selectedRoadId: string | null; setSelectedRoadId: (id: string | null) => void };
export const useDashboardStore = create<DashboardState>((set) => ({
  selectedRoadId: null,
  setSelectedRoadId: (selectedRoadId) => set({ selectedRoadId }),
}));
