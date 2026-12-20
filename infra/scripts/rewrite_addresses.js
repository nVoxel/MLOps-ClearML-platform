// Run by rewrite-addresses.sh inside mongosh, which prepends
//   const MAPPING = [[old, new], ...]; const DRY_RUN = true|false;
// Replaces every old address prefix in every string of every document in the
// ClearML databases. Only plain objects and arrays are walked; BSON values
// (ObjectId, dates, numbers, binary) are left untouched.

function rewrite(value) {
  if (typeof value === "string") {
    let out = value;
    for (const [from, to] of MAPPING) out = out.split(from).join(to);
    return out;
  }
  if (Array.isArray(value)) return value.map(rewrite);
  // Documents come from another JS realm, so compare by tag, not constructor;
  // BSON values carry _bsontype.
  if (value !== null && Object.prototype.toString.call(value) === "[object Object]" && !value._bsontype) {
    const out = {};
    for (const key of Object.keys(value)) out[key] = rewrite(value[key]);
    return out;
  }
  return value;
}

for (const dbName of ["backend", "auth"]) {
  const database = db.getSiblingDB(dbName);
  for (const name of database.getCollectionNames()) {
    const collection = database.getCollection(name);
    let changed = 0;
    collection.find().forEach((doc) => {
      const updated = rewrite(doc);
      if (JSON.stringify(EJSON.serialize(updated)) === JSON.stringify(EJSON.serialize(doc))) return;
      changed++;
      if (!DRY_RUN) collection.replaceOne({ _id: doc._id }, updated);
    });
    if (changed) print(`${dbName}.${name}: ${changed} documents ${DRY_RUN ? "would change" : "updated"}`);
  }
}
