// The home page's copy of sample er-001 and of the reference prices. A browser
// test compares every value with data/samples/er-001 and data/codeset.
import { money } from "./words";

export const BILL_LINES = [
  { id: "bill-1", time: "18:20", code: "DEMO-102", description: "Emergency visit, complex", cents: 117000 },
  { id: "bill-2", time: "18:45", code: "DEMO-202", description: "Metabolic blood panel", cents: 4800, mark: 4 },
  { id: "bill-3", time: "18:45", code: "DEMO-203", description: "Single electrolyte test", cents: 1400, mark: 4 },
  { id: "bill-4", time: "18:45", code: "DEMO-201", description: "Blood count panel", cents: 3600 },
  { id: "bill-5", time: "22:10", code: "DEMO-201", description: "Blood count panel", cents: 3600 },
  { id: "bill-6", time: "19:05", code: "DEMO-301", description: "Chest image, two views", cents: 14000, mark: 1 },
  { id: "bill-7", time: "19:05", code: "DEMO-301", description: "Chest image, two views", cents: 14000, mark: 1 },
  { id: "bill-8", time: "19:30", code: "DEMO-401", description: "IV fluid, first hour", cents: 126000, mark: 3 },
  { id: "bill-9", time: "20:30", code: "DEMO-402", description: "IV fluid, additional hour", cents: 19500 },
  { id: "bill-10", code: "DEMO-901", description: "Medical supplies", cents: 8500 },
];

export const BILL_TOTALS = {
  charges: 312400,
  adjustments: 110400,
  insurancePaid: 136800,
  patientDue: 65200,
};

export const EOB_TOTALS = {
  billed: 312400,
  notAllowed: 110400,
  planPaid: 160800,
  patientOwes: 41200,
};

/** Reference prices of the codes that the page compares with. */
export const REFERENCE_CENTS = {
  emergencyVisit: 78000,
  ivFirstHour: 21000,
  ivAdditionalHour: 6500,
};

/** A price is marked above this many times its reference price. */
export const HIGH_PRICE_TIMES = 3;

const amountDue = money(BILL_TOTALS.patientDue);
const [visit, , , , , , , ivFirst, ivMore] = BILL_LINES;
const ivMoreUnits = 2;
const times = (cents: number, reference: number) => cents / reference;

const IV_HIGH_PRICE = `${money(ivFirst.cents)} is ${times(ivFirst.cents, REFERENCE_CENTS.ivFirstHour)} times the reference price of ${money(REFERENCE_CENTS.ivFirstHour)}.`;

/** The four possible errors, by the number that marks them. */
export const NOTES = [
  {
    mark: 1,
    title: "Possible duplicate charge",
    text: "The chest image is listed twice, with the same code, date, time and price. One of the two lines may be a mistake.",
    amount: money(14000),
    sure: "High",
  },
  {
    mark: 2,
    title: "Possible mismatch with the insurance",
    text: `The bill asks for ${amountDue}. The insurance statement for the same visit says the patient owes ${money(EOB_TOTALS.patientOwes)}.`,
    amount: money(BILL_TOTALS.patientDue - EOB_TOTALS.patientOwes),
    sure: "High",
  },
  {
    mark: 3,
    title: "Possible high price",
    text: `${IV_HIGH_PRICE} That is not proof of an error, but the hospital can explain it.`,
    amount: "Amount not known",
    sure: "Low",
  },
  {
    mark: 4,
    title: "Possible code conflict",
    text: "The metabolic blood panel already includes the single electrolyte test, so the two are not normally charged together.",
    amount: money(1400),
    sure: "Medium",
  },
];

const TWO_BLOOD_COUNTS = "The blood count is on the bill twice. The times differ, 18:45 and 22:10, and";

/** Why each of the other lines is not marked. */
export const NOT_MARKED: Record<string, { title: string; text: string }> = {
  "bill-1": {
    title: "Not marked",
    text: `This visit is listed once. Its price is ${times(visit.cents, REFERENCE_CENTS.emergencyVisit)} times the reference price, and the app marks a price only above ${HIGH_PRICE_TIMES} times.`,
  },
  "bill-4": {
    title: "Not marked, but a good question",
    text: `${TWO_BLOOD_COUNTS} the second line has a code for a separate session. So the app leaves both alone.`,
  },
  "bill-5": {
    title: "Not marked, but a good question",
    text: `${TWO_BLOOD_COUNTS} this line has a code for a separate session. So the app leaves both alone.`,
  },
  "bill-9": {
    title: "Not marked",
    text: `These are ${ivMoreUnits} more hours after the first one, at ${money(ivMore.cents / ivMoreUnits)} each. That is ${times(ivMore.cents / ivMoreUnits, REFERENCE_CENTS.ivAdditionalHour)} times the reference price.`,
  },
  "bill-10": {
    title: "Not marked",
    text: "There is no reference price for supplies, so the app cannot say whether this price is high.",
  },
};

/** The note of the opened sample about the IV fluid line, in the words of its saved results. */
export const HIGH_PRICE_NOTE = `Code ${ivFirst.code} is charged ${money(ivFirst.cents)} for 1 unit. That is more than ${HIGH_PRICE_TIMES} times the reference price of ${money(REFERENCE_CENTS.ivFirstHour)}. A high price is not proof of an error, but you can ask the hospital to explain it.`;
