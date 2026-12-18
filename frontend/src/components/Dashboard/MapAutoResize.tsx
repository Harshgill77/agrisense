import { useEffect } from "react";
import { useMap } from "react-leaflet";

/**
 * Leaflet measures its box once, when the map is created. The box can still grow after that
 * (the side panel finishes rendering, fonts load, the window is resized), and Leaflet then
 * only draws tiles for the old size, so part of the map stays grey.
 * This re-measures the map whenever its box changes size. Put it inside a <MapContainer>.
 */
const MapAutoResize: React.FC = () => {
  const map = useMap();

  useEffect(() => {
    const container = map.getContainer();
    let frame = 0;
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => map.invalidateSize({ animate: false }));
    });
    observer.observe(container);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [map]);

  return null;
};

export default MapAutoResize;
