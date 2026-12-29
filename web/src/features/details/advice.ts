/** Role D's general advice for each kind of problem, in plain words. HOLMES has not tested any of it on this incident. */
const OPTION: Record<string, [string, string]> = {
  repair_data_contract: ["Change the agreement instead", "If the new column is meant to stay, update the agreed columns. The owner has to say yes, and old rows are not repaired."],
  revise_query_logic: ["Rewrite the query by hand", "If a part of the change was wanted, keep that part. Other reports can change too, so check older numbers."],
  investigate_further: ["Look further first", "Good if you think the change was made on purpose. The problem stays until then."],
};
const DATA: [string, string] = ["Correct the rules for this data", "If the units or limits were never clear, agree on them with the owner first."];
export const option = (category: string | undefined, kind: string | null) => (category === "repair_data_contract" && kind === "data_quality" ? DATA : OPTION[category ?? ""]);

/** What to watch from now on, and a test that would have caught the problem. */
export const WATCH: Record<string, string> = {
  schema_contract: "Compare the columns with the agreed list before every load.", sql_transform: "Compare the total in the report with the sum of the raw orders, every day.", data_quality: "Check units and impossible values before the report goes out.",
  data_pipeline: "Watch how many rows arrive each day.", api_dependency: "Watch how often the outside service fails or answers late.",
};
export const TEST: Record<string, string> = { schema_contract: "The file has exactly the agreed columns.", sql_transform: "The total in the report equals the sum of the raw orders.", data_quality: "Every amount has a clear unit and stays inside the agreed limits." };

export const FIXCHECK: Record<string, string> = { package_integrity: "The evidence and the decision record are unchanged", patch_applicability: "The change fits the file", static_semantics: "The change does what it should", synthetic_fixture: "The new numbers are right" };
export const CANNOT: Record<string, string> = { arbitrary_sql: "change data in a database", subprocess: "start other programs", artifact_execution: "run files from the evidence", network: "use the internet", apply_patch: "apply a fix", source_write: "change the original files" };
