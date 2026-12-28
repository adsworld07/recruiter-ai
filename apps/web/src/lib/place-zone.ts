/**
 * The time zone of the place a role is in, so interview times start in the
 * candidate's day rather than the recruiter's. Only places with one answer are
 * listed; anything else, or two places in different zones, gives null and the
 * form keeps the recruiter's own time zone. The recruiter sees it and can change it.
 */

const PLACES: Record<string, string[]> = {
  "Asia/Kolkata": ["india", "bengaluru", "bangalore", "mumbai", "bombay", "delhi", "new delhi", "ncr", "gurgaon", "gurugram", "noida",
    "hyderabad", "chennai", "madras", "pune", "kolkata", "calcutta", "ahmedabad", "jaipur", "kochi", "cochin", "indore", "chandigarh",
    "coimbatore", "thiruvananthapuram", "trivandrum", "lucknow", "nagpur", "mysuru", "mysore", "goa", "bhubaneswar", "vadodara", "surat"],
  "Europe/London": ["uk", "united kingdom", "great britain", "england", "scotland", "wales", "london", "manchester", "leeds", "bristol",
    "edinburgh", "glasgow", "cardiff", "liverpool", "sheffield", "nottingham", "belfast"],
  "Europe/Dublin": ["ireland", "dublin"],
  "Europe/Paris": ["france", "paris", "lyon"],
  "Europe/Berlin": ["germany", "berlin", "munich", "hamburg", "frankfurt", "cologne", "stuttgart", "dusseldorf"],
  "Europe/Amsterdam": ["netherlands", "amsterdam", "rotterdam", "utrecht", "eindhoven"],
  "Europe/Madrid": ["madrid", "barcelona"],
  "Europe/Lisbon": ["lisbon", "porto"],
  "Europe/Rome": ["italy", "rome", "milan"],
  "Europe/Zurich": ["switzerland", "zurich", "geneva"],
  "Europe/Stockholm": ["sweden", "stockholm"],
  "Europe/Copenhagen": ["copenhagen"],
  "Europe/Warsaw": ["poland", "warsaw", "krakow"],
  "America/New_York": ["new york", "nyc", "boston", "washington dc", "philadelphia", "atlanta", "miami"],
  "America/Chicago": ["chicago", "austin", "dallas", "houston"],
  "America/Denver": ["denver"],
  "America/Los_Angeles": ["san francisco", "los angeles", "seattle", "san diego", "san jose", "bay area"],
  "America/Toronto": ["ontario", "toronto", "ottawa", "montreal"],
  "America/Vancouver": ["vancouver"],
  "America/Sao_Paulo": ["sao paulo", "rio de janeiro"],
  "Asia/Dubai": ["uae", "united arab emirates", "dubai", "abu dhabi"],
  "Asia/Riyadh": ["saudi arabia", "riyadh", "jeddah"],
  "Asia/Singapore": ["singapore"],
  "Asia/Kuala_Lumpur": ["malaysia", "kuala lumpur"],
  "Asia/Manila": ["philippines", "manila"],
  "Asia/Hong_Kong": ["hong kong"],
  "Asia/Tokyo": ["japan", "tokyo"],
  "Asia/Karachi": ["pakistan", "karachi", "lahore"],
  "Asia/Dhaka": ["bangladesh", "dhaka"],
  "Asia/Colombo": ["sri lanka", "colombo"],
  "Africa/Nairobi": ["kenya", "nairobi"],
  "Africa/Lagos": ["nigeria", "lagos"],
  "Africa/Johannesburg": ["south africa", "johannesburg", "cape town"],
  "Australia/Sydney": ["sydney"],
  "Australia/Melbourne": ["melbourne"],
  "Australia/Brisbane": ["brisbane"],
  "Pacific/Auckland": ["auckland"],
};

export function placeZone(place: string | null | undefined): string | null {
  const words = ` ${(place ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^a-z]+/g, " ").trim()} `;
  const found = Object.entries(PLACES).filter(([, names]) => names.some((n) => words.includes(` ${n} `)));
  return found.length === 1 ? found[0][0] : null;
}

/** "London", "New York": how people say whose time it is. */
export function zoneCity(zone: string): string {
  return zone === "Asia/Kolkata" ? "India" : (zone.split("/").pop() ?? zone).replace(/_/g, " ");
}
