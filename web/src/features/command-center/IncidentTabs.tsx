import { NavLink } from "react-router";
import "./command-center.css";
import "./guides.css";

export const ABOUT = "Everything HOLMES has been asked to look at, and the guides it follows.";
export const IncidentTabs = () => <nav aria-label="Incidents"><ul className="tabs flat plain"><li><NavLink to="/incidents" end>All incidents</NavLink></li><li><NavLink to="/incidents/guides">Guides</NavLink></li></ul></nav>;
