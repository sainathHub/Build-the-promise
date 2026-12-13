# Factory Promise Management System

---

# 1. Problem

The present system carries only one question that its. 

Can the factory promise this product, quantity and the delivery date.. else what is the delay

> Can the factory promise this product, quantity and the delivery date? Else what is the delay ?
> 

---

# 2. High-Level Architecture

The entire process have an entire of 7 stages we go through to get this final estimation of actual delay or the estimation

| Service | Information it owns |
| --- | --- |
| **Mailbox** | Enquiries, customer replies, internal forwards, message threads, and attachments |
| **ERP** | Products, two-level BOM, stock, prices with validity dates, quotations, and orders |
| **Production** | Three production lines, calendars, shifts, holidays, work orders, and 12 months of planned-versus-actual completion history |

We use these above integrations  for the factual data within the processes. 

## 2.2 The Over all flow

The present system follows the below flow from extraction of the current promise → internal system analysis → promise adjustments if any.

1. CUSTOMER ENQUIRY

2. UNDERSTAND THE REQUEST
    
    We extract the present promise (product + quantity + delivery estimation) 
    
3. FETCH FACTORY INFORMATION
    
    All details for the product and their sub - part dependancy hierarchy along with their availabilities and any delays
    
4. MATERIAL ANALYSIS
    
    Now we will use the above information to analyse the delay based on the availability or arrival time of the products. 
    
5. PRODUCTION ANALYSIS
    
    The product production route will be fetched from the product information we have fetched in the step 3. And we use the production line information along with their schedules to come up with optimized schedules..
    
6. PRODUCTION SCHEDULING
    
    The user will use this scheduler to finalize the sequence of production. 
    
7. DELIVERY ESTIMATION
    
    Now we will come up with final estimation from above information
    
8. HUMAN REVIEW AND APPROVAL

9. PRODUCTION MONITORING
    
    Now we monitor each production delays and other real time data to adjust the delays and deliver the updated delivery estimates.
    
10. IMPACT ANALYSIS AND REPLANNING
    
    Now we go through a thorough impact analysis and update the delivery estimates 
    
11. HUMAN DECISION
    
    We introduce a human in loop for review and approval
    
12. CUSTOMER COMMUNICATION
    
    Notify the customer with updated information
    
13. HISTORICAL AUDIT
    
    We store the delays and the production line information to adjust and add context to the future estimations. 
    

we will go through each step in the below in depth

---

# 

# Stage 1 — Customer Enquiry

## 1. Objective

Receive a customer enquiry through the Mailbox system and store the original message so that the next stage can understand what the customer is requesting.

At this stage, we only capture the enquiry and its basic context. We do not yet extract the product, quantity, or requested delivery date, and we do not perform material or production calculations.

## 2. Integration

**Required system: Mailbox stand-in**

The assignment requires the Mailbox to hold:

- Customer enquiries.
- Customer replies.
- Internal forwards.
- Message threads.
- Attachments.

The Mailbox must run as a separate process and expose documented interfaces to the main application.

## 3. Incoming Message Structure

Example of the information received from the Mailbox:

```json
{
  "message_id": "MSG_001",
  "thread_id": "THREAD_001",
  "sender": {
    "name": "Customer Representative",
    "email": "buyer@example.test"
  },
  "recipients": [
    "sales@factory.example.test"
  ],
  "subject": "Delivery request - 60mm Coupling",
  "body": "We need 250 units of the 60mm Coupling by December 20. Please confirm.",
  "attachments": [],
  "received_at": "2026-12-13T16:40:00+05:30"
}
```

All values are illustrative.

## 4. Internal Enquiry Structure

After receiving the message, the main application creates an enquiry record.

```json
{
  "enquiry_id": "ENQ_001",
  "customer_id": "CUST_001",
  "factory_id": "FACTORY_001",
  "message_id": "MSG_001",
  "thread_id": "THREAD_001",
  "source": "EMAIL",
  "status": "NEW",
  "created_at": "2026-12-13T16:40:00+05:30"
}
```

Customer and factory identifiers should be resolved from trusted mailbox metadata or application configuration. They should not be guessed by the LLM.

## 5. Processing Flow

1. Customer sends an email.
2. Mailbox stores the message, thread information, and attachment references.
3. Main application retrieves the message and its relevant context.
4. Main application creates an internal enquiry record.
5. The enquiry is passed to the next stage.

Detailed duplicate-enquiry handling is intentionally left for a later step.

## 6. Proposed Mailbox Interfaces

The following are example API routes. The assignment requires documented interfaces but does not prescribe these exact routes.

```jsx
GET /messages/{message_id}
GET /threads/{thread_id}
GET /messages/{message_id}/attachments
```

## 7. Output of Stage 1

The output is an enquiry record linked to the original message and thread.

```json
{
  "enquiry_id": "ENQ_001",
  "customer_id": "CUST_001",
  "factory_id": "FACTORY_001",
  "message_id": "MSG_001",
  "thread_id": "THREAD_001",
  "status": "NEW",
  "created_at": "2026-12-13T16:40:00+05:30"
}
```

## 8. Handoff to Stage 2

**Next stage: Understand the Request**

Stage 2 receives the enquiry and message context. It will extract and validate the customer's requirements, such as:

- Product.
- Quantity.
- Unit of measure.
- Requested delivery date.
- Any reference to a previously discussed estimate or promise.

Stage 1 preserves the original communication; Stage 2 interprets it.

# Stage 2 — Understand the Request

## 1. Objective

Convert the customer enquiry from Stage 1 into a structured request that the application can process.

The system needs to understand:

- Which product the customer is asking for.
- How many units are required.
- Which unit of measure is being used.
- The requested delivery date, if one is specified.
- Whether the customer refers to a previously discussed estimate or promise.
- Whether any important information is missing or ambiguous.

The LLM helps interpret the message. The application validates the extracted values and keeps customer-stated information separate from verified factory records.

## 2. Input from Stage 1

Stage 2 receives the enquiry record and its original message context.

Example:

```json
{
  "enquiry_id": "ENQ_001",
  "customer_id": "CUST_001",
  "factory_id": "FACTORY_001",
  "message_id": "MSG_001",
  "thread_id": "THREAD_001",
  "status": "NEW"
}
```

The application retrieves the original message and relevant thread context from the Mailbox stand-in.

## 3. LLM Request Extraction

Example customer message:

> We need 250 units of the 60mm Coupling by December 20. Ravi already confirmed December 15 was possible. Please confirm today.
> 

The LLM extracts the information explicitly present in the message.

### Extracted request structure

```json
{
  "enquiry_id": "ENQ_001",

  "product_mention": "60mm Coupling",
  "quantity": 250,
  "unit_of_measure": "pieces",

  "requested_delivery_date": "2026-12-20",

  "previous_promise_reference": {
    "mentioned": true,
    "person_mentioned": "Ravi",
    "date_mentioned": "2026-12-15",
    "reference_text": "Ravi already confirmed December 15 was possible"
  },

  "missing_information": [],
  "ambiguities": []
}
```

The values are illustrative.

**Important:** The date requested by the customer and the date they say was previously discussed are two different pieces of information.

The LLM records the reference to December 15. It must not assume that December 15 is an accepted commitment. The application must verify any previous estimate, offer, or commitment against its own records.

## 4. Validation by the Application

After extraction, the backend validates the structured request.

It checks that:

- A product description has been provided.
- Quantity is present and greater than zero.
- The unit of measure is captured, or can be safely resolved later.
- The requested date is valid and unambiguous, if provided.
- The extracted data has the expected types and format.
- Any reference to a previous estimate or promise is retained for verification.

Product catalogue matching happens in **Stage 3 — Product Identification**. Stage 2 captures the customer's product wording; it does not invent or guess an ERP product ID.

## 5. Clarification Handling

If the message does not provide enough information, or contains an ambiguity that affects the request, the system should ask the customer or sales representative for clarification.

Example:

```json
{
  "enquiry_id": "ENQ_001",
  "extraction_status": "NEEDS_CLARIFICATION",
  "clarification_questions": [
    "Could you confirm whether the requested quantity is 250 individual pieces or 250 sets?"
  ]
}
```

The system should not silently guess missing or conflicting information.

If the request is sufficiently clear, it can proceed to Stage 3.

## 6. Normalized Request Output

Once the extracted information is validated, Stage 2 produces a normalized request.

```json
{
  "request_id": "REQ_001",
  "enquiry_id": "ENQ_001",
  "customer_id": "CUST_001",
  "factory_id": "FACTORY_001",

  "product_mention": "60mm Coupling",
  "product_id": null,

  "quantity": 250,
  "unit_of_measure": "pieces",
  "requested_delivery_date": "2026-12-20",

  "previous_promise_reference": {
    "mentioned": true,
    "date_mentioned": "2026-12-15",
    "verification_status": "PENDING"
  },

  "request_status": "VALIDATED"
}
```

`product_id` remains unresolved until Stage 3. The previous-promise reference remains pending until checked against the application's estimation and commitment records.

## 7. Integration

Stage 2 uses:

- **Mailbox stand-in:** Retrieve the original message and relevant thread context.
- **LLM:** Extract the request fields and identify ambiguity.
- **Main application:** Validate the extracted structure and create the normalized request.

The LLM should return structured data matching the agreed schema. The backend validates it before passing it to the estimation workflow.

No inventory, production, or delivery calculations happen in this stage.

## 8. Output and Handoff to Stage 3

The output is a validated, normalized customer request.

**Next stage: Product Identification and Factory Information Retrieval**

Stage 3 will use the customer's product wording to find the canonical product in ERP and retrieve its product details and applicable BOM.

---

## 9. Stage 2 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Understand what the customer is requesting |
| Input | Enquiry record and original message/thread |
| Main integration | LLM + Mailbox context |
| Extracted information | Product wording, quantity, unit, requested date, previous-promise reference |
| Backend processing | Type checking, validation, ambiguity and missing-information checks |
| Output | Normalized customer request |
| Next stage | Product Identification and Factory Information Retrieval |

**Key principle:** The LLM extracts what the customer said. The backend validates it. A customer-mentioned date is not treated as a factory-confirmed promise until verified against the system's records.

# Stage 3 — Fetch Factory Information

## 1. Objective

Retrieve the factory data needed to analyse whether the requested product and quantity can be supported.

This stage gathers and normalizes information from the ERP and Production stand-ins. It does **not** calculate material delays, production availability, a schedule, or the final delivery estimate. Those calculations belong to the next stages.

The output is a factory-data package that can be used by:

- **Stage 4 — Material Analysis**
- **Stage 5 — Production Analysis**

## 2. Input from Stage 2

Stage 3 receives the normalized customer request.

```json
{
  "request_id": "REQ_001",
  "enquiry_id": "ENQ_001",
  "customer_id": "CUST_001",
  "factory_id": "FACTORY_001",
  "product_mention": "60mm Coupling",
  "product_id": null,
  "quantity": 250,
  "unit_of_measure": "pieces",
  "requested_delivery_date": "2026-12-20",
  "request_status": "VALIDATED"
}
```

The product ID may not yet be known. The application must resolve the customer's product description against the factory's ERP catalogue.

## 3. Integrations

This stage reads data from two required stand-ins.

| Stand-in | Information retrieved |
| --- | --- |
| **ERP** | Product catalogue, product details, two-level BOM, inventory, reservations, and open customer orders |
| **Production** | Production lines, supported operations/capabilities, calendars, shifts, holidays, work orders, planned maintenance, downtime, and production history |

The assignment explicitly identifies these systems and their data responsibilities. Some fields, such as a separate manufacturing route or incoming purchase-supply feed, may be part of our proposed model if we choose to include them.

## 4. Information to Retrieve

### 4.1 Product Details — ERP

Resolve the product mention to one canonical product record.

Retrieve:

- Product ID.
- Product name and SKU.
- Unit of measure.
- Product status.
- Product-specific constraints.
- Applicable BOM reference/version.
- Manufacturing route or operation sequence, if represented in the factory data.

Example:

```json
{
  "product_id": "PROD_001",
  "product_name": "60mm Coupling",
  "sku": "CPL_060",
  "unit_of_measure": "pieces",
  "is_active": true,
  "bom_id": "BOM_001",
  "bom_version": 1,
  "manufacturing_route": [
    "CUTTING",
    "MACHINING",
    "ASSEMBLY",
    "QUALITY_CHECK"
  ]
}
```

The route is an illustrative proposed field. The assignment requires products and a two-level BOM but does not prescribe this exact product schema.

### 4.2 Bill of Materials — ERP

Retrieve the applicable two-level BOM for the resolved product.

The BOM must provide:

- Component IDs and names.
- Quantity required per parent.
- Unit of measure.
- Parent-child relationships.
- Applicable BOM version/effectivity, where available.

Example:

```json
{
  "bom_id": "BOM_001",
  "product_id": "PROD_001",
  "version": 1,
  "components": [
    {
      "component_id": "SUB_001",
      "component_name": "Inner Insert",
      "quantity_required": 1,
      "unit_of_measure": "pieces",
      "children": [
        {
          "component_id": "RAW_001",
          "component_name": "Steel Blank",
          "quantity_required": 1,
          "unit_of_measure": "pieces"
        },
        {
          "component_id": "RAW_002",
          "component_name": "Rubber Seal",
          "quantity_required": 1,
          "unit_of_measure": "pieces"
        }
      ]
    },
    {
      "component_id": "RAW_003",
      "component_name": "Fastener Set",
      "quantity_required": 1,
      "unit_of_measure": "sets"
    }
  ]
}
```

This is an illustrative two-level BOM. The assignment specifically requires two-level BOM support and shared sub-components across products.

### 4.3 Inventory and Existing Orders — ERP

Retrieve stock information for the product's required components.

For each component, obtain:

- Physical on-hand quantity.
- Existing reserved quantity.
- Blocked or quality-hold quantity, if represented.
- Existing allocations or open-order references needed to understand reservations.
- Incoming supply and expected receipt dates, if the stand-in models them.

Example:

```json
{
  "factory_id": "FACTORY_001",
  "inventory": [
    {
      "component_id": "RAW_001",
      "on_hand": 500,
      "reserved": 150,
      "blocked": 20
    },
    {
      "component_id": "RAW_002",
      "on_hand": 400,
      "reserved": 100,
      "blocked": 0
    },
    {
      "component_id": "RAW_003",
      "on_hand": 350,
      "reserved": 50,
      "blocked": 10
    }
  ]
}
```

The values are illustrative.

The assignment explicitly requires stock that is partly reserved and sub-components shared between products. Incoming purchase-supply information is an optional extension unless it is included in the provided or seeded data.

### 4.4 Production Resources and Schedules — Production

Retrieve the production information needed by later production analysis.

For each production line, obtain:

- Line ID and name.
- Supported operations or capabilities.
- Active status.
- Calendar reference.
- Working days and shifts.
- Holidays.
- Planned maintenance.
- Unplanned downtime.
- Existing work orders and planned time intervals.

Example:

```json
{
  "factory_id": "FACTORY_001",
  "production_lines": [
    {
      "line_id": "LINE_001",
      "line_name": "Cutting Line",
      "supported_operations": ["CUTTING"],
      "calendar_id": "CAL_001",
      "status": "ACTIVE"
    },
    {
      "line_id": "LINE_002",
      "line_name": "Machining Line",
      "supported_operations": ["MACHINING"],
      "calendar_id": "CAL_002",
      "status": "ACTIVE"
    },
    {
      "line_id": "LINE_003",
      "line_name": "Assembly Line",
      "supported_operations": ["ASSEMBLY"],
      "calendar_id": "CAL_003",
      "status": "ACTIVE"
    }
  ]
}
```

This is a proposed example of the three production lines. The actual capabilities must come from the factory data.

Calendar, work-order, maintenance, and downtime records should be retrieved through the documented Production interfaces and associated with the relevant line IDs.

### 4.5 Production History — Production

Retrieve the available 12 months of planned-versus-actual completion history.

Relevant fields include:

- Work-order ID.
- Product or product family.
- Production line.
- Planned completion date.
- Actual completion date.
- Planned quantity.
- Completed quantity.

This history will be used in later stages to understand line performance and calculate delivery likelihood. Stage 3 only retrieves and normalizes it; it does not calculate probabilities.

Example:

```json
{
  "work_order_id": "WO_090",
  "product_id": "PROD_002",
  "line_id": "LINE_002",
  "planned_completion_date": "2026-10-12",
  "actual_completion_date": "2026-10-14",
  "planned_quantity": 100,
  "completed_quantity": 100
}
```

## 5. Processing Flow

1. Receive the normalized request from Stage 2.
2. Use `factory_id` to select the correct factory stand-ins.
3. Resolve the customer's product description against the ERP product catalogue.
4. Retrieve the product details and applicable two-level BOM.
5. Collect the component IDs from the BOM.
6. Retrieve inventory and relevant reservation/open-order information for those components.
7. Retrieve the factory's production lines and their capabilities.
8. Retrieve the relevant calendars, shifts, holidays, maintenance, downtime, and work orders.
9. Retrieve the available planned-versus-actual production history.
10. Normalize the responses into the application's internal data structures.
11. Record source timestamps or versions so the data used by later calculations can be identified.

If a required record is missing, inconsistent, or ambiguous, the application should record that condition rather than silently inventing a value.

## 6. Proposed Integration Interfaces

These are example API routes for our local stand-ins. The assignment requires documented interfaces but does not mandate these exact routes.

### ERP

```
GET /products?search={product_mention}
GET /products/{product_id}
GET /products/{product_id}/bom
GET /inventory?component_ids=...
GET /orders?factory_id={factory_id}&status=open
```

Optional, if incoming supply is included:

```
GET /purchase-orders?component_ids=...
```

### Production

```
GET /production-lines?factory_id={factory_id}
GET /calendars/{calendar_id}
GET /work-orders?factory_id={factory_id}
GET /maintenance?factory_id={factory_id}
GET /downtime?factory_id={factory_id}
GET /production-history?factory_id={factory_id}&period=12_months
```

The main application should use documented service adapters rather than accessing the stand-ins' databases directly.

## 7. Consolidated Factory Data Output

After retrieval, the application creates a normalized factory-data package for the requested product and factory.

```json
{
  "request_id": "REQ_001",
  "factory_id": "FACTORY_001",
  "product": {},
  "bom": {},
  "inventory": [],
  "open_orders": [],
  "production_lines": [],
  "calendars": [],
  "work_orders": [],
  "maintenance_events": [],
  "downtime_events": [],
  "production_history": [],
  "snapshot": {
    "snapshot_id": "SNAP_001",
    "retrieved_at": "2026-12-13T16:45:00+05:30"
  }
}
```

The empty objects and arrays are placeholders for the retrieved records. The snapshot metadata is included so later calculations can be traced to the factory data used.

## 8. What Stage 3 Does Not Do

Stage 3 only retrieves, resolves, and normalizes factory information.

It does not:

- Calculate gross component requirements.
- Calculate usable inventory or material shortages.
- Calculate material-ready dates.
- Select the best production line.
- Calculate available production intervals.
- Calculate operation processing durations.
- Generate a production schedule.
- Calculate a delivery date or probability.
- Create quotations, reservations, or commitments.

Those responsibilities belong to later stages.

## 9. Output and Handoff

The output is a normalized factory-data package containing the resolved product, BOM, inventory, existing orders, production resources, calendars, work orders, events, and historical records.

This package is passed to:

- **Stage 4 — Material Analysis:** Uses the BOM and inventory records to calculate component requirements, material availability, shortages, and material-ready dates.
- **Stage 5 — Production Analysis:** Uses the manufacturing route, production lines, calendars, work orders, events, and processing data to analyse resource feasibility.

---

## 10. Stage 3 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Retrieve and normalize factory information |
| Main integrations | ERP and Production |
| ERP data | Product details, two-level BOM, stock, reservations, open orders |
| Production data | Three lines, calendars, shifts, holidays, work orders, maintenance, downtime, history |
| Processing performed | Product resolution, data retrieval, validation, normalization, snapshot identification |
| Output | Normalized factory-data package |
| Next stage | Material Analysis |

**Key principle:** Stage 3 gathers the facts. Later stages calculate what those facts mean for material availability and production feasibility.

# Stage 4 — Material Analysis

## 1. Objective

Determine whether the factory has enough usable materials and sub-components to fulfil the requested product quantity, and identify when the required materials will be available.

This stage uses the factory information retrieved in Stage 3.

It answers:

- What components are required for the requested product quantity?
- How much of each component is required?
- How much usable stock is available?
- Are any components short?
- Is there incoming supply, and when is it expected?
- What finished-product quantity can the available materials support?
- When will all materials required for the full requested quantity be ready?

This stage does not analyse production-line availability or calculate the final customer delivery date.

## 2. Input from Stage 3

Stage 4 receives the normalized factory-data package.

The relevant information is:

| Input | Purpose |
| --- | --- |
| Customer request | Product ID, requested quantity, and unit |
| Product details | Confirm product unit and applicable product rules |
| BOM | Identify components and sub-components required |
| Inventory | Read on-hand, reserved, and blocked quantities |
| Existing orders/reservations | Account for stock already allocated to other demand |
| Incoming supply | Use expected receipt dates if this information is available in the factory data |

## 3. Step A — Calculate Component Requirements

First, use the product's applicable two-level Bill of Materials to determine the components required for the requested quantity.

Example request:

```json
{
  "product_id": "PROD_001",
  "product_name": "60mm Coupling",
  "quantity": 250,
  "unit_of_measure": "pieces"
}
```

Example BOM:

```json
{
  "bom_id": "BOM_001",
  "product_id": "PROD_001",
  "components": [
    {
      "component_id": "SUB_001",
      "component_name": "Inner Insert",
      "quantity_required": 1,
      "unit_of_measure": "pieces",
      "children": [
        {
          "component_id": "RAW_001",
          "component_name": "Steel Blank",
          "quantity_required": 1,
          "unit_of_measure": "pieces"
        },
        {
          "component_id": "RAW_002",
          "component_name": "Rubber Seal",
          "quantity_required": 1,
          "unit_of_measure": "pieces"
        }
      ]
    },
    {
      "component_id": "RAW_003",
      "component_name": "Fastener Set",
      "quantity_required": 1,
      "unit_of_measure": "sets"
    }
  ]
}
```

For a direct component:

```
required_component_quantity =
    requested_product_quantity
    × component_quantity_per_parent
```

For a two-level BOM, multiply the quantities through the parent-child relationships.

For this example:

| Component | Requirement per coupling | Required quantity |
| --- | --- | --- |
| Inner Insert | 1 | 250 |
| Steel Blank | 1 per insert | 250 |
| Rubber Seal | 1 per insert | 250 |
| Fastener Set | 1 | 250 sets |

The calculation must respect units of measure and any applicable BOM yield or quantity rules if they are represented in the data.

**Important:** Avoid double-counting a sub-assembly. The factory's BOM/sourcing rules must tell us whether to consume a stocked sub-assembly or manufacture it from its child components.

## 4. Step B — Calculate Usable Inventory

After calculating the required quantities, retrieve the inventory records for each required component.

Example inventory:

```json
{
  "factory_id": "FACTORY_001",
  "inventory": [
    {
      "component_id": "RAW_001",
      "on_hand": 500,
      "reserved": 150,
      "blocked": 20
    },
    {
      "component_id": "RAW_002",
      "on_hand": 400,
      "reserved": 100,
      "blocked": 0
    },
    {
      "component_id": "RAW_003",
      "on_hand": 350,
      "reserved": 50,
      "blocked": 10
    }
  ]
}
```

All values are illustrative.

Calculate usable stock for each component:

```
usable_stock =
    on_hand
    - reserved
    - blocked
```

Example:

| Component | On-hand | Reserved | Blocked | Usable stock |
| --- | --- | --- | --- | --- |
| Steel Blank | 500 | 150 | 20 | 330 |
| Rubber Seal | 400 | 100 | 0 | 300 |
| Fastener Set | 350 | 50 | 10 | 290 |

Compare the usable stock with the required quantity:

```
shortage_quantity =
    max(0, required_quantity - usable_stock)
```

For the example request:

| Component | Required | Usable stock | Shortage |
| --- | --- | --- | --- |
| Steel Blank | 250 | 330 | 0 |
| Rubber Seal | 250 | 300 | 0 |
| Fastener Set | 250 | 290 | 0 |

All required components are available in this example.

Reservations must be counted exactly once. The application should have a clear source of truth for ERP reservations and any temporary reservations created by our own offer workflow.

## 5. Step C — Account for Incoming Supply

If the factory data contains incoming supply, use its quantity and expected receipt date to determine future material availability.

Example:

```json
{
  "component_id": "RAW_002",
  "required_quantity": 250,
  "on_hand": 200,
  "reserved": 100,
  "blocked": 0,
  "incoming_supply": [
    {
      "quantity": 150,
      "expected_receipt_date": "2026-12-15",
      "status": "CONFIRMED"
    }
  ]
}
```

Usable stock now:

```
200 - 100 - 0 = 100
```

Current shortage:

```
250 - 100 = 150
```

If the incoming quantity is eligible under the factory's policy and is received as expected, the full requirement may be available on December 15.

Incoming supply must not be treated as current stock. If no reliable receipt date is available, the system should report the shortage and indicate that the full material-ready date is unknown.

Incoming purchase-supply data is an optional extension unless it is present in the provided or seeded factory data.

## 6. Step D — Determine Material Readiness

Calculate a readiness date for every required component.

For a full order that requires all components before production begins:

```
full_quantity_material_ready_date =
    latest_ready_date_among_required_components
```

Example:

| Component | Required quantity | Material-ready date |
| --- | --- | --- |
| Inner Insert | 250 | December 11 |
| Rubber Seal | 250 | December 13 |
| Fastener Set | 250 sets | December 15 |

Therefore:

```
Material-ready date = December 15
```

We use the latest required component date because the independent materials can become available in parallel. We do not add their individual waiting periods together.

If the BOM includes sub-assemblies that must be manufactured in the factory, their production and dependency time must be handled with the production route and scheduling logic. This stage should not pretend that an internally manufactured sub-assembly is immediately available merely because its raw materials exist.

## 7. Step E — Determine Material-Supported Quantity

The system should also calculate how much finished product the available materials can support.

For a simple BOM with independent components and no yield or batch complications:

```
supported_quantity_for_component =
    floor(usable_component_quantity
          / component_quantity_per_finished_product)

material_supported_quantity =
    minimum supported quantity across required components
```

Example:

| Component | Required per coupling | Usable stock | Finished units supported |
| --- | --- | --- | --- |
| Outer Casing | 1 | 300 | 300 |
| Rubber Seal | 1 | 180 | 180 |
| Fastener Set | 1 | 220 | 220 |

```
material_supported_quantity = min(300, 180, 220)
                             = 180
```

The materials currently support 180 finished couplings.

If incoming supply is included, the application can calculate how this supported quantity changes at future receipt dates.

For more complex BOMs, the calculation must account for nested component quantities, units, yield, set/pack conversions, and batch constraints.

## 8. Stage 4 Output — Material Analysis Result

The output should contain both component-level findings and a consolidated product-level result.

Example:

```json
{
  "request_id": "REQ_001",
  "product_id": "PROD_001",
  "requested_quantity": 250,

  "material_analysis": {
    "status": "FEASIBLE",
    "immediately_supported_quantity": 180,
    "full_quantity_supported": true,
    "full_quantity_material_ready_date": "2026-12-15"
  },

  "component_results": [
    {
      "component_id": "RAW_001",
      "required_quantity": 250,
      "usable_stock": 300,
      "shortage_quantity": 0,
      "material_ready_date": "2026-12-11"
    },
    {
      "component_id": "RAW_002",
      "required_quantity": 250,
      "usable_stock": 180,
      "shortage_quantity": 70,
      "incoming_quantity": 70,
      "expected_receipt_date": "2026-12-15",
      "material_ready_date": "2026-12-15"
    },
    {
      "component_id": "RAW_003",
      "required_quantity": 250,
      "usable_stock": 220,
      "shortage_quantity": 30,
      "incoming_quantity": 30,
      "expected_receipt_date": "2026-12-13",
      "material_ready_date": "2026-12-13"
    }
  ],

  "limiting_component": "RAW_002",
  "assumptions": [],
  "data_snapshot_id": "SNAP_001"
}
```

All values are illustrative.

The output should make clear:

- How much can be supported immediately.
- Whether the full requested quantity is supported.
- Which components are short.
- When incoming supply is expected, if known.
- When all materials for the full quantity are expected to be ready.
- Which component is limiting the material availability.

## 9. What Stage 4 Does Not Do

Material Analysis does not:

- Select production lines.
- Check production calendars or shifts.
- Calculate production-line availability.
- Calculate operation processing durations.
- Generate a production schedule.
- Calculate the final customer delivery date.
- Create a quotation, reservation, or commitment.

It produces material requirements, availability, shortages, and readiness information for the later scheduling process.

## 10. Handoff to the Next Stage

**Next stage: Stage 5 — Production Analysis**

Stage 5 will use:

- The product's manufacturing route.
- Production line capabilities.
- Production calendars and shifts.
- Existing work orders.
- Maintenance and downtime.
- Processing parameters.

The Production Analysis result will eventually be combined with the Material Analysis result in the Production Scheduling Engine.

---

## 11. Stage 4 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Determine material feasibility |
| Main integration | ERP |
| Primary inputs | Product, BOM, inventory, reservations, and incoming supply if available |
| Main calculations | BOM requirements, usable stock, shortages, material-supported quantity, material-ready dates |
| Output | Component-level and product-level material analysis |
| Next stage | Production Analysis |

**Key principle:** Material Analysis determines how much of the requested product the available materials can support and when the required materials will be ready. It does not determine when the factory can finish production or deliver the order.

# Stage 5 — Production Analysis

## 1. Objective

Determine which production resources can perform the operations required by the product, when those resources are available, and how much processing time the requested quantity requires.

This stage uses the product/manufacturing information and Production data retrieved in Stage 3, together with the material result from Stage 4 as a planning constraint.

It does not select the final production sequence or create a customer delivery commitment. It prepares the resource and duration information for Stage 6 — Production Scheduling.

## 2. Inputs

- Resolved product and manufacturing route.
- Requested quantity and unit.
- Material feasibility result and material-ready information.
- Production-line master data and supported operations.
- Production calendars, shifts, and holidays.
- Existing work orders.
- Planned maintenance and downtime.
- Processing parameters, if represented in the factory data.

## 3. Integration

**Main integration: Production stand-in**

Product details and manufacturing route come from ERP/product configuration. Production supplies line capabilities, calendars, work orders, maintenance, downtime, and historical production records.

Processing standards may be provided as seeded production configuration or derived from suitable historical records. The assignment explicitly requires planned-versus-actual completion history but does not prescribe a separate processing-parameters API.

## 4. Step A — Identify Eligible Production Resources

Read the product's manufacturing route and match each required operation to all production lines that support it.

Example route:

```
CUTTING -> MACHINING -> ASSEMBLY -> QUALITY_CHECK
```

Example resource mapping:

```json
{
  "operation_resources": [
    {
      "operation_code": "CUTTING",
      "eligible_line_ids": ["LINE_001"]
    },
    {
      "operation_code": "MACHINING",
      "eligible_line_ids": ["LINE_002"]
    },
    {
      "operation_code": "ASSEMBLY",
      "eligible_line_ids": ["LINE_003"]
    },
    {
      "operation_code": "QUALITY_CHECK",
      "eligible_resource_ids": ["QC_RESOURCE_001"]
    }
  ]
}
```

The quality-check resource above is illustrative. Do not invent a fourth production line: model inspection as a separate resource or operation only if the factory data supports it.

Keep all eligible alternatives. Do not select a line simply because it appears first.

## 5. Step B — Determine Resource Availability

For every eligible line/resource:

1. Read the applicable calendar.
2. Expand recurring working days and shifts into concrete time intervals over the planning horizon.
3. Exclude holidays and non-working periods.
4. Exclude planned maintenance and confirmed downtime.
5. Exclude time already occupied by scheduled or in-progress work orders and other valid allocations.
6. Preserve the remaining free intervals.

Example interval:

```json
{
  "line_id": "LINE_002",
  "available_intervals": [
    {
      "start_at": "2026-12-14T08:00:00+05:30",
      "end_at": "2026-12-14T12:00:00+05:30"
    },
    {
      "start_at": "2026-12-14T14:00:00+05:30",
      "end_at": "2026-12-14T16:00:00+05:30"
    }
  ]
}
```

The intervals are illustrative. Keeping separate intervals matters: a total of six free hours is not equivalent to one continuous six-hour slot.

## 6. Step C — Calculate Operation Duration Requirements

For each operation and eligible resource, retrieve the relevant processing parameters.

A simple model is:

```
operation_duration =
    setup_time
    + quantity × cycle_time_per_unit
```

If the source provides a rate:

```
run_time = quantity / production_rate
```

Include applicable setup, changeover, batch, and operation constraints. Use line-specific parameters where available.

These are required working durations. The actual elapsed time depends on the calendar and the slots available to the scheduler.

## 7. Stage 5 Output — Production Analysis Result

```json
{
  "request_id": "REQ_001",
  "product_id": "PROD_001",
  "requested_quantity": 250,
  "operation_requirements": [
    {
      "operation_code": "CUTTING",
      "eligible_line_ids": ["LINE_001"],
      "required_duration_minutes": 280
    },
    {
      "operation_code": "MACHINING",
      "eligible_line_ids": ["LINE_002"],
      "required_duration_minutes": 795
    },
    {
      "operation_code": "ASSEMBLY",
      "eligible_line_ids": ["LINE_003"],
      "required_duration_minutes": 395
    }
  ],
  "resource_availability": [],
  "material_ready_constraints": [],
  "analysis_status": "READY_FOR_SCHEDULING"
}
```

The durations and values are illustrative. `resource_availability` should contain the intervals obtained from the factory calendars and existing work.

## 8. What Stage 5 Does Not Do

It does not:

- Choose the final production sequence.
- Reserve line capacity.
- Move existing committed work.
- Produce the final customer delivery date.
- Create an offer or commitment.

Those actions belong to scheduling and commitment-management stages.

## 9. Handoff to Stage 6

**Next stage: Production Scheduling**

Stage 6 receives eligible resources, available intervals, operation durations, material constraints, operation dependencies, existing work, and commitments. It uses these inputs to generate feasible production plans.

---

## 10. Stage 5 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Determine resource eligibility, available intervals, and operation duration requirements |
| Main integration | Production, with product route/configuration |
| Inputs | Product route, material constraints, lines, calendars, work orders, events, processing parameters |
| Output | Production analysis result |
| Next stage | Production Scheduling |

**Key principle:** Production Analysis determines where and when operations could run, and how much resource time they require. The scheduler decides how to allocate that time.

# Stage 6 — Production Scheduling

## 1. Objective

Generate feasible production plans by combining material readiness, production-resource availability, processing duration, operation sequence, and existing factory commitments.

The scheduler should help the planner compare alternatives and select a production sequence. A proposed schedule is not yet a customer commitment and must not silently change existing accepted promises.

## 2. Inputs

Stage 6 receives:

- Normalized customer request.
- Material analysis result from Stage 4.
- Production analysis result from Stage 5.
- Product manufacturing route and operation dependencies.
- Existing work orders and accepted commitments.
- Current reservations and resource allocations.
- Factory scheduling rules and priorities.

## 3. Integration

**Main component: Internal deterministic scheduling engine**

It reads normalized data from:

- ERP: orders, inventory/reservation facts, and product/BOM data.
- Production: line calendars, work orders, resource events, and production records.
- Internal application: temporary reservations and accepted commitments.

The scheduler is part of the main application; it is not an LLM-generated plan.

## 4. Scheduling Process

1. Load a consistent factory planning snapshot.
2. Include existing work orders and accepted commitments.
3. Check when the required materials are available for each operation.
4. Identify eligible resources for each operation.
5. Find free resource intervals that can fit the required processing duration.
6. Respect operation sequence and dependencies.
7. Respect line calendars, shifts, breaks, holidays, maintenance, and downtime.
8. Prevent overlapping allocations on the same resource.
9. Consider shared materials and competing orders.
10. Generate one or more feasible candidate plans.
11. Compare plans using the documented factory objective.
12. Return the alternatives and their impacts to the planner.

A simple earliest-feasible heuristic may be a reasonable first implementation under the assignment timebox. The design should state its limits. Do not claim a mathematically global optimum unless the method actually establishes one.

## 5. Candidate Plan Comparison

The scheduler may compare plans using factors such as:

- Delivery date and lateness against due dates.
- Overtime or additional production cost.
- Setup and changeover cost.
- Disruption to existing work.
- Impact on accepted customer commitments.
- Material waiting time and resource utilization.

The exact objective and weights must be documented as engineering decisions.

Example candidate plans:

```json
{
  "schedule_id": "SCH_001",
  "request_id": "REQ_001",
  "candidate_plans": [
    {
      "plan_id": "PLAN_A",
      "description": "Earliest feasible completion",
      "planned_operations": [],
      "production_completion_at": "2026-12-18T16:00:00+05:30",
      "additional_cost": 500,
      "affected_commitments": []
    },
    {
      "plan_id": "PLAN_B",
      "description": "Lower-cost plan",
      "planned_operations": [],
      "production_completion_at": "2026-12-20T16:00:00+05:30",
      "additional_cost": 0,
      "affected_commitments": []
    }
  ],
  "planning_snapshot_id": "SNAP_001"
}
```

All values are illustrative.

## 6. Planner Interaction

The planner can:

- Review candidate schedules.
- Compare dates, resource assignments, costs, and impacts.
- Select a proposed plan.
- Request another plan or adjust permitted planning preferences.
- See which existing commitments would be affected by a change.

A planner selection at this stage is a proposed internal production plan. Any production change that requires authorisation must have a recorded human decision. Customer-facing offers and commitments are handled in later stages.

## 7. Stage 6 Output

The output is a selected or proposed schedule containing:

- Schedule and plan IDs.
- Operation-to-resource assignments.
- Planned start and end intervals for each operation.
- Material consumption/readiness assumptions.
- Expected production completion.
- Costs and relevant trade-offs.
- Existing commitments affected.
- Planning snapshot and algorithm version.

## 8. What Stage 6 Does Not Do

It does not:

- Treat a proposed plan as a permanent reservation.
- Automatically change accepted customer promises.
- Send a customer offer without the required approval.
- Generate a probability using an LLM.

## 9. Handoff to Stage 7

**Next stage: Delivery Estimation**

Stage 7 uses the selected candidate schedule, production completion information, applicable inspection/dispatch lead times, and historical performance to calculate the customer-facing delivery estimate and likelihood.

---

## 10. Stage 6 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Generate and compare feasible production schedules |
| Main component | Internal deterministic scheduler |
| Inputs | Material result, production result, work orders, commitments, scheduling rules |
| Output | Candidate schedules and proposed selected plan |
| Next stage | Delivery Estimation |

**Key principle:** The scheduler allocates factory resources across competing work. It produces proposed plans for review; it does not independently make customer promises.

---

# Stage 7 — Delivery Estimation

## 1. Objective

Convert the selected production plan into a customer-facing estimate containing the quantity the factory can support, the estimated delivery date, the likelihood of meeting that date, and the reasons and risks behind the result.

All dates, quantities, and likelihoods must be calculated from factory data and deterministic business logic.

## 2. Inputs

- Validated customer request.
- Material feasibility result.
- Selected or proposed production schedule.
- Planned operation completion dates.
- Product-specific inspection or finishing requirements.
- Dispatch and transport lead times, if provided.
- Historical planned-versus-actual production data.
- Current constraints, assumptions, and risks.

## 3. Integration

**Main component: Internal estimation engine**

Data sources:

- Production: planned and actual completion history.
- ERP/product configuration: product requirements and any relevant dispatch/lead-time data.
- Stage 4: material feasibility.
- Stage 6: candidate/selected production schedule.

The LLM may explain the result but cannot calculate or alter its numerical fields.

## 4. Step A — Determine Supported Quantity

Determine how much of the requested quantity the selected plan can complete by the requested date.

The result should distinguish:

- Requested quantity.
- Quantity feasible by the requested date.
- Earliest feasible completion of the full quantity.

If partial delivery is supported, represent the quantities and dates separately.

## 5. Step B — Calculate Completion and Delivery Dates

Keep these dates distinct:

1. **Production completion:** Required manufacturing operations finish.
2. **Ready to dispatch:** Required inspection, packing, or dispatch preparation finishes.
3. **Customer delivery:** Transport or delivery lead time is included, if that information is part of the factory model.

Do not label production completion as customer delivery when later stages are required.

Compare the calculated customer delivery date with the customer's requested date:

```
can_meet_requested_date =
    estimated_customer_delivery_date
    <= requested_delivery_date
```

If the requested date is not supplied, report the earliest feasible delivery date.

## 6. Step C — Calculate Delivery Probability

The assignment requires a numeric likelihood and says it will be compared with actual historical outcomes.

Define the event being predicted. For example:

> Probability that the complete requested quantity will be delivered on or before the requested delivery date under the current plan.
> 

Use historical planned-versus-actual results. A simple baseline may calculate the on-time rate for a documented group of comparable jobs:

```
historical_on_time_rate =
    comparable_jobs_completed_on_or_before_plan
    / total_comparable_completed_jobs
```

Avoid over-relying on very small samples. A documented smoothing or statistical method may be used, and the method must be evaluated against historical records not used to fit it.

The result should include:

- Numeric probability.
- Method/version.
- Relevant sample size or confidence limitation.
- Calibration/evaluation information where available.

If the historical data is insufficient, report that limitation rather than presenting false precision.

## 7. Stage 7 Output — Estimation Result

```json
{
  "estimation_id": "EST_001",
  "request_id": "REQ_001",
  "schedule_id": "SCH_001",

  "requested_quantity": 250,
  "feasible_quantity_by_requested_date": 250,

  "requested_delivery_date": "2026-12-20",
  "estimated_production_completion_date": "2026-12-17",
  "estimated_customer_delivery_date": "2026-12-18",

  "can_meet_requested_date": true,
  "delivery_probability": 0.92,

  "basis": [
    "Required materials are expected to be ready before production starts.",
    "The selected production plan uses eligible resources."
  ],

  "constraints": [],
  "risks": [],
  "assumptions": [],

  "input_snapshot_id": "SNAP_001",
  "algorithm_version": "estimator-v1"
}
```

All values are illustrative and must be calculated from the actual factory data.

## 8. LLM Responsibility

The LLM can turn the structured estimate into a clear explanation for a sales representative or planner.

It must not:

- Invent a delivery date.
- Change the supported quantity.
- Generate a probability by intuition.
- Hide material or production constraints.
- Present a proposed estimate as an accepted commitment.

With the LLM disabled, the same normalized request and factory-data snapshot must produce the same numerical result.

## 9. What Stage 7 Does Not Do

It does not:

- Send an offer automatically.
- Create a permanent commitment.
- Reserve capacity indefinitely.
- Change existing accepted promises.

Those activities require the approval and commitment workflow.

## 10. Handoff to Stage 8

**Next stage: Human Review and Approval**

The reviewer receives the estimation, its basis, risks, assumptions, and proposed production plan. They decide whether the proposed customer-facing offer may proceed.

---

## 11. Stage 7 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Calculate the customer-facing delivery estimate |
| Main component | Deterministic estimation engine |
| Inputs | Schedule, material result, dispatch requirements, production history |
| Main calculations | Supported quantity, completion/delivery dates, delivery probability |
| Output | Explainable estimation result |
| Next stage | Human Review and Approval |

**Key principle:** The estimation is calculated from data. The LLM explains it; a human authorises the customer-facing promise.

---

# Stage 8 — Human Review and Approval

## 1. Objective

Allow an authorised person to review the proposed production plan and delivery estimate before a customer-facing offer is issued or a production change is made.

This stage ensures that the system records the human decision required by the assignment.

## 2. Inputs

The reviewer receives:

- Customer request and context.
- Resolved product and requested quantity.
- Material analysis result.
- Production analysis result.
- Candidate or selected production plan.
- Estimated production completion and customer delivery dates.
- Delivery probability.
- Constraints, risks, and assumptions.
- Applicable quotation/pricing information when preparing an offer.

## 3. Integration

**Main application: Planner interface and approval workflow**

Supporting data:

- ERP for prices, price validity, quotations, and orders.
- Production for the proposed schedule and current work information.
- Internal estimation store for the calculation and its snapshot.

## 4. Review Information

The planner should be able to inspect:

| Information | Why it is shown |
| --- | --- |
| Requested quantity and date | Understand the customer's requirement |
| Feasible quantity | See what the factory can support |
| Estimated delivery date | Review the proposed date |
| Delivery probability | Understand likelihood of holding the date |
| Material constraints | Understand supply-related limitations |
| Production plan | Inspect resource assignments and sequence |
| Existing commitments affected | Understand the impact on other customers |
| Risks and assumptions | Understand what could make the estimate wrong |
| Quotation details | Review the applicable commercial offer |

## 5. Human Decision Structure

Example:

```json
{
  "approval_id": "APR_001",
  "request_id": "REQ_001",
  "estimation_id": "EST_001",
  "schedule_id": "SCH_001",

  "reviewer_id": "USER_001",
  "decision": "APPROVED",
  "decision_reason": "Reviewed the delivery estimate and proposed production plan.",
  "decided_at": "2026-12-13T17:00:00+05:30"
}
```

Possible decisions include:

- `APPROVED`
- `REJECTED`
- `NEEDS_REVISION`

These are proposed application states.

## 6. Processing Flow

1. Present the estimation and its supporting information to the planner/authorised reviewer.
2. Allow the reviewer to inspect the proposed plan, risks, and affected commitments.
3. Record the reviewer's decision, identity, timestamp, and reason.
4. If revision is requested, return the request to the relevant planning step.
5. If approved, allow the quotation/offer workflow to proceed.
6. Preserve the approved estimation and schedule version.

Approval of an estimate or plan does not, by itself, mean the customer has accepted the offer. Offer acceptance and commitment creation are handled in Stage 9/10 of the business lifecycle, as defined by the implementation.

## 7. What Stage 8 Does Not Do

It does not:

- Treat the customer's request as an accepted commitment.
- Send an unapproved customer message.
- Automatically move existing production work.
- Convert an estimate into a commitment without the required acceptance and reservation handling.

## 8. Output and Handoff

**Next stage: Offer and Reservation Management**

An approved estimation can proceed to quotation and offer preparation. The offer workflow must create safe, time-limited reservations and record customer acceptance or expiry.

---

## 9. Stage 8 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Review and authorise a proposed estimate/plan |
| Main integration | Internal approval workflow and planner interface |
| Inputs | Estimation, schedule, risks, constraints, quotation details |
| Processing | Review, approve/reject/request revision, record decision |
| Output | Recorded approval decision |
| Next stage | Offer and Reservation Management |

**Key principle:** A system-generated estimate is a recommendation. A recorded authorised human decision controls whether it can become a customer-facing offer or an approved production change.

---

# Stage 9 — Production Monitoring

## 1. Objective

Monitor factory conditions after an offer or commitment exists, detect changes that may affect production plans or customer promises, and trigger impact analysis when needed.

Monitoring observes changes. It does not independently rewrite accepted commitments.

## 2. Events to Monitor

The assignment explicitly names examples of factory changes:

- A production line stops.
- Stock is used.
- A new order arrives.
- Work finishes late.

Other useful events may include:

- Maintenance is added or changed.
- A work order is rescheduled.
- Incoming supply is delayed, if incoming supply is modelled.

## 3. Integration

- **Production stand-in:** line status, downtime, maintenance, work-order progress, and completion updates.
- **ERP stand-in:** stock changes, orders, and reservation updates.
- **Internal event worker:** receives or polls events and triggers impact analysis.
- **Internal commitment store:** identifies active accepted commitments.

## 4. Event Structure

Example production event:

```json
{
  "event_id": "EVT_001",
  "factory_id": "FACTORY_001",
  "event_type": "LINE_DOWNTIME_STARTED",
  "resource_id": "LINE_002",
  "effective_start_at": "2026-12-15T08:00:00+05:30",
  "effective_end_at": "2026-12-16T16:00:00+05:30",
  "reason": "Unexpected breakdown",
  "recorded_at": "2026-12-15T08:05:00+05:30"
}
```

Example stock event:

```json
{
  "event_id": "EVT_002",
  "factory_id": "FACTORY_001",
  "event_type": "INVENTORY_CHANGED",
  "component_id": "RAW_002",
  "quantity_delta": -50,
  "recorded_at": "2026-12-15T09:00:00+05:30"
}
```

These event types and structures are proposed examples.

## 5. Processing Flow

1. Receive an event from ERP or Production, or detect it through polling.
2. Validate its factory, source, identifier, and timestamp.
3. Record the event.
4. Avoid processing the same event more than once.
5. Determine which resources, components, work orders, or time intervals may be affected.
6. Find relevant active commitments and reservations.
7. Create an impact-analysis job for potentially affected commitments.
8. Track event-processing status and failures.

The event worker should refresh relevant source data before recalculating. An event is a trigger; the latest authoritative service data is used for the new calculation.

## 6. Monitoring Output

```json
{
  "monitoring_job_id": "MON_001",
  "event_id": "EVT_001",
  "factory_id": "FACTORY_001",
  "affected_resource_ids": ["LINE_002"],
  "impact_analysis_status": "PENDING",
  "detected_at": "2026-12-15T08:06:00+05:30"
}
```

## 7. Important Controls

- Event processing must be idempotent.
- Late or repeated events must not create duplicate replanning jobs or reservations.
- Keep both event time and recorded/received time.
- Do not assume an event's reported end time is certain if the factory has not confirmed it.
- Monitoring must support the requirement to notify customers of committed-date changes within 15 minutes of the system knowing about them. The actual decision and notification workflow is handled downstream.

## 8. What Stage 9 Does Not Do

It does not:

- Automatically move production work.
- Automatically revise accepted customer delivery dates.
- Decide which recovery plan is best.
- Send unapproved customer notifications.

## 9. Handoff to Stage 10

**Next stage: Impact Analysis and Replanning**

The monitoring worker passes the event reference, affected resource/component scope, and relevant commitment references to the impact-analysis workflow.

---

## 10. Stage 9 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Detect and record changes in factory conditions |
| Main integrations | ERP, Production, internal event worker |
| Inputs | Stock, order, work-order, line, maintenance, and downtime events |
| Processing | Validate, record, deduplicate, identify potentially affected work |
| Output | Impact-analysis job |
| Next stage | Impact Analysis and Replanning |

**Key principle:** Monitoring detects that factory conditions changed. It triggers analysis; it does not silently change promises.

---

# Stage 10 — Impact Analysis and Replanning

## 1. Objective

Determine which existing promises may be affected by a factory change, recalculate the relevant production plans, and propose alternative actions for a human to review.

The assignment requires every affected promise to be identified and each proposal to state the outcome it protects, its cost, and the risk of doing nothing.

## 2. Inputs

- Factory event from Stage 9.
- Latest relevant ERP and Production data.
- Current work orders and production schedules.
- Active accepted commitments.
- Temporary offer reservations.
- Material reservations and inventory balances.
- Original estimates and their planning snapshots.

## 3. Integration

- ERP for current products, stock, orders, and reservations.
- Production for current line status, calendars, work orders, and events.
- Internal scheduling/estimation engine for recalculation.
- Internal commitment and audit stores for accepted promises and prior versions.

## 4. Step A — Identify Affected Commitments

For the triggering event, identify:

- The resource or component affected.
- The event's effective time interval.
- Work orders that use the affected resource or material.
- Commitments linked to those work orders or allocations.
- Downstream operations that depend on the affected work.

Do not assume every order in a factory is affected. Establish the dependency between the event and each potentially affected schedule.

## 5. Step B — Refresh and Recalculate

1. Retrieve the latest relevant source data.
2. Build a new planning snapshot.
3. Re-run material analysis if stock or incoming supply changed.
4. Re-run production analysis if resource availability changed.
5. Invoke the same deterministic scheduling engine.
6. Calculate revised completion and delivery estimates.
7. Compare the new result with each existing commitment.

The original estimate and commitment must remain preserved. Replanning creates a new proposed version; it does not rewrite history.

## 6. Step C — Generate Recovery Proposals

Possible proposal categories, depending on what the factory data supports, include:

- Use another eligible line.
- Move work to a later available slot.
- Split production or delivery if permitted.
- Use overtime or an additional shift if supported.
- Reallocate material or production capacity with explicit impact on other orders.
- Keep the existing plan and accept the risk.

Do not invent options that the factory cannot execute.

Each proposal should state:

1. **Outcome protected:** Which customer promise or factory objective does this option protect?
2. **Action:** What production or material change is proposed?
3. **Cost:** Overtime, additional setup, expedited supply, disruption, or other measurable cost.
4. **Impact:** Which other commitments move, and by how much?
5. **Risk of doing nothing:** What is likely to happen if the current plan remains unchanged?
6. **Revised estimate:** New dates, quantities, and likelihood, calculated by the engine.

## 7. Example Impact Report

```json
{
  "impact_report_id": "IMP_001",
  "event_id": "EVT_001",
  "factory_id": "FACTORY_001",
  "affected_commitments": [
    {
      "commitment_id": "COM_001",
      "current_committed_date": "2026-12-20",
      "revised_estimated_date": "2026-12-22",
      "at_risk": true
    }
  ],
  "proposals": [
    {
      "proposal_id": "PROP_A",
      "action": "Use an alternative eligible resource",
      "protected_outcome": "Protect COM_001 delivery date",
      "estimated_cost": 500,
      "other_commitment_impact": [],
      "risk_of_no_action": "Current plan may miss the committed date.",
      "revised_delivery_date": "2026-12-20"
    },
    {
      "proposal_id": "PROP_B",
      "action": "Keep the current plan",
      "protected_outcome": "Avoid additional production cost",
      "estimated_cost": 0,
      "other_commitment_impact": [],
      "risk_of_no_action": "Delivery may move to December 22."
    }
  ],
  "decision_status": "AWAITING_HUMAN_DECISION"
}
```

All values are illustrative. Costs and dates must be calculated or sourced from actual factory data and documented assumptions.

## 8. What Stage 10 Does Not Do

It does not:

- Automatically apply a recovery proposal.
- Automatically change an accepted customer promise.
- Send a customer notification before the required approval.
- Delete or overwrite the original plan.

## 9. Handoff to Stage 11

**Next stage: Human Decision**

The impact report and recovery proposals are presented to an authorised person. The person chooses whether to approve, reject, or request another plan.

---

## 10. Stage 10 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Identify affected promises and generate recovery proposals |
| Main integrations | ERP, Production, scheduler, commitments, audit |
| Inputs | Factory event, latest data, work orders, commitments |
| Processing | Impact detection, recalculation, proposal comparison |
| Output | Impact report and alternatives |
| Next stage | Human Decision |

**Key principle:** Replanning calculates what could be done and what it would cost. A human decides which action, if any, should be taken.

---

# Stage 11 — Human Decision

## 1. Objective

Capture an authorised person's decision about proposed changes to production or existing commitments after impact analysis.

This stage is distinct from the initial human review in Stage 8:

- **Stage 8:** Review and authorise the initial estimate/offer.
- **Stage 11:** Decide what to do when a later factory change puts existing plans or promises at risk.

## 2. Inputs

- Impact report from Stage 10.
- Affected commitment details.
- Proposed recovery plans.
- Revised dates, quantities, and probabilities.
- Cost and impact of each proposal.
- Risk of doing nothing.
- Current production and commitment state.

## 3. Integration

**Main component: Internal planner interface and approval workflow**

The workflow reads from:

- Impact-analysis records.
- Production schedules and work orders.
- Commitment store.
- Audit store.

It writes the decision and, if approved, sends the authorised action to the relevant production/commitment service.

## 4. Decision Structure

Example:

```json
{
  "decision_id": "DEC_001",
  "impact_report_id": "IMP_001",
  "proposal_id": "PROP_A",
  "decision_maker_id": "USER_001",
  "decision": "APPROVED",
  "reason": "Approved the alternative resource to protect the customer commitment.",
  "decided_at": "2026-12-15T09:30:00+05:30"
}
```

Possible decision values:

- `APPROVED`
- `REJECTED`
- `NEEDS_REVISION`

These are proposed application states.

## 5. Processing Flow

1. Present the impact report and alternatives to the authorised decision-maker.
2. Show the outcome each proposal protects, its cost, the affected commitments, and the risk of doing nothing.
3. Capture the selected proposal or rejection.
4. Record the decision-maker, timestamp, and reason.
5. If approved, apply the authorised production/schedule change through the relevant service.
6. Update the current schedule and commitment state without overwriting historical estimates.
7. If rejected or revision is requested, preserve the existing state and optionally return to Stage 10 for another proposal.
8. Trigger customer communication when an approved decision changes customer-visible committed information.

A production change must not be applied without a recorded decision unless a rule approved in advance explicitly covers it.

## 6. Output

A recorded decision and its resulting action status.

```json
{
  "decision_id": "DEC_001",
  "impact_report_id": "IMP_001",
  "decision": "APPROVED",
  "action_status": "APPLIED",
  "updated_schedule_id": "SCH_002",
  "audit_record_id": "AUD_010"
}
```

## 7. What Stage 11 Does Not Do

It does not:

- Generate recovery plans itself.
- Recalculate dates by manual guesswork.
- Silently modify production records.
- Send an unapproved customer message.

## 8. Handoff to Stage 12

**Next stage: Customer Communication**

If an approved decision changes a customer's committed date or other permitted order information, the communication workflow prepares and sends the appropriate update.

---

## 9. Stage 11 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Approve, reject, or request revision of recovery actions |
| Main integration | Internal human approval and planner workflow |
| Inputs | Impact report and proposed actions |
| Processing | Review, record decision, apply authorised change |
| Output | Recorded decision and resulting action status |
| Next stage | Customer Communication |

**Key principle:** The system recommends actions; an authorised person decides whether to apply them.

---

# Stage 12 — Customer Communication

## 1. Objective

Send approved customer communications and provide customers with the latest order information they are authorised to see.

This stage handles both:

- Initial approved offers or confirmations.
- Updates when an approved decision changes a committed customer delivery date.

## 2. Integration

- **Mailbox stand-in:** Send and receive customer messages and maintain threads.
- **Customer Feed stand-in:** Expose the permitted status and information for each customer's own orders.
- **Internal approval workflow:** Verify that the communication is authorised.
- **Commitment store:** Retrieve the current committed dates and order status.

## 3. Data Required

- Customer ID and verified recipient.
- Order and commitment IDs.
- Approved message content or structured facts.
- Current committed delivery date.
- Revised committed delivery date, if changed.
- Order status.
- Last-updated timestamp.
- Human approval or applicable pre-approved rule.
- Customer-visible fields and permissions.

## 4. Initial Offer Communication

After the estimation and quotation have passed the required approval process:

1. Retrieve the approved quotation and proposed delivery terms.
2. Verify the offer is still valid.
3. Verify temporary holds are active.
4. Prepare the customer message from approved structured data.
5. Record the human decision authorising the send, unless a pre-approved rule applies.
6. Send through the Mailbox stand-in.
7. Preserve the sent message and link it to the enquiry/offer.

The customer must not be told that an estimate is a confirmed commitment before acceptance has been recorded.

## 5. Changed Commitment Communication

When an approved production decision changes a committed delivery date:

1. Retrieve the latest authorised commitment.
2. Determine exactly what changed.
3. Prepare a customer-appropriate explanation.
4. Exclude internal-only information and other customers' data.
5. Record the required human decision or approved rule.
6. Send the update through Mailbox.
7. Update the Customer Feed.
8. Record the notification timestamp and result.

The assignment requires the customer to be told about a change to their committed date within 15 minutes of the system knowing it. The design should measure the notification deadline from the time the system detects/records the relevant change.

## 6. Customer Feed Structure

Example:

```json
{
  "customer_id": "CUST_001",
  "order_id": "ORDER_001",
  "commitment_id": "COM_001",
  "order_status": "IN_PRODUCTION",
  "committed_delivery_date": "2026-12-20",
  "last_updated_at": "2026-12-15T10:00:00+05:30"
}
```

Only fields approved for customer visibility should be returned.

## 7. Proposed Interfaces

Mailbox:

```
POST /messages/send
GET  /threads/{thread_id}
```

Customer Feed:

```
GET /customers/{customer_id}/orders
GET /customers/{customer_id}/orders/{order_id}
```

These are proposed local interface routes.

## 8. Privacy and Approval Controls

- Enforce customer ownership and authorisation in the backend.
- Never expose another customer's name, orders, or priority.
- Do not expose internal reasons that the customer is not entitled to know.
- Do not send customer messages without a recorded human decision unless a pre-approved rule covers the action.
- Preserve the sent message and the exact customer-visible facts.

## 9. Output

A communication record containing:

- Message ID.
- Customer and order references.
- Communication type.
- Approved content/version.
- Authorising decision or rule.
- Sent timestamp and delivery status.
- Customer Feed update reference, if applicable.

## 10. Handoff

Customer communication may trigger a customer reply, which returns to Stage 1 through the Mailbox. The updated commitment remains under Stage 9 monitoring.

---

## 11. Stage 12 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Send approved customer updates and maintain customer-visible status |
| Main integrations | Mailbox and Customer Feed |
| Inputs | Approved offer/decision and authorised commitment data |
| Processing | Prepare, approve, send, update feed, record result |
| Output | Customer communication and customer-specific status |
| Next activity | Continue monitoring and preserve the communication in audit |

**Key principle:** Customers receive accurate, timely information about their own orders—never unapproved estimates or internal information.

---

# Stage 13 — Historical Audit

## 1. Objective

Preserve the information and decisions behind every answer so that the system can explain exactly what it said and what it knew at the time.

The assignment specifically requires the system to reproduce a past answer as it stood when it was given, even if later data shows that production was already slipping.

Audit is a cross-cutting responsibility throughout the workflow. Stage 13 describes the consolidated audit and historical-retrieval capability; records should be created as each earlier stage runs, not only at the end.

## 2. Integration

**Main component: Internal audit store**

It receives records from:

- Mailbox ingestion and communication.
- Request extraction.
- ERP and Production data snapshots/references.
- Material and production analysis.
- Scheduling and estimation.
- Human approvals.
- Offers, reservations, and commitments.
- Monitoring events and replanning.
- Customer notifications.

## 3. What Must Be Preserved?

For each important enquiry, estimate, offer, commitment, event, and decision, preserve the relevant facts.

### Estimation record

- Estimation ID and request ID.
- Original customer message reference.
- Resolved product and quantity.
- Requested delivery date.
- Factory-data snapshot ID and source versions/timestamps.
- Material analysis result.
- Production analysis result.
- Candidate and selected schedule.
- Calculated supported quantity and dates.
- Delivery probability and method/version.
- Constraints, assumptions, and risks.
- Algorithm version.
- Created timestamp.
- Exact explanation or customer-visible content associated with the result.

### Approval and commitment record

- Approval/decision ID.
- Decision-maker.
- Decision and reason.
- Decision timestamp.
- Offer and reservation references.
- Accepted quantity and date.
- Commitment ID and current status.
- Links to the estimate and schedule that led to the commitment.

### Event and replanning record

- Event ID and source.
- Event effective time and recorded time.
- Affected resources, components, work orders, and commitments.
- Replanning snapshot.
- Proposed alternatives and costs.
- Human decision.
- Applied schedule version.
- Customer notification references and timestamps.

## 4. Example Estimation Audit Structure

```json
{
  "audit_record_id": "AUD_001",
  "record_type": "ESTIMATION_CREATED",

  "estimation_id": "EST_001",
  "request_id": "REQ_001",
  "factory_id": "FACTORY_001",

  "input_snapshot_id": "SNAP_001",
  "algorithm_version": "estimator-v1",
  "probability_method_version": "probability-v1",

  "result": {
    "requested_quantity": 250,
    "estimated_delivery_date": "2026-12-18",
    "delivery_probability": 0.92
  },

  "explanation_reference": "EXPLANATION_001",
  "created_at": "2026-12-13T17:00:00+05:30"
}
```

All values are illustrative. The stored result must correspond to the actual calculation performed.

## 5. Historical Reproduction

When an authorised user asks why the system previously gave a particular date:

1. Locate the original estimation by request, estimate, or commitment reference.
2. Load the original input snapshot or source versions.
3. Load the original algorithm and probability-method versions.
4. Retrieve the exact stored numerical result.
5. Retrieve the explanation or customer-visible message associated with that result.
6. Present the answer as it stood at the original timestamp.
7. Clearly distinguish it from any newer recalculation.

Do not recompute the old result using today's data and present it as the historical answer.

## 6. Immutable History

A new calculation or revised schedule creates a new record/version.

For example:

```
EST_001 — Original estimate created
    |
    v
EST_002 — Recalculation after line breakdown
    |
    v
EST_003 — Recalculation after approved recovery plan
```

The original estimation remains available. A later result must not overwrite it.

Corrections should be recorded as new audit events or versions with references to the prior records.

## 7. Output

The audit capability provides:

- A complete history for an enquiry/order/commitment.
- The exact historical estimation result.
- The input snapshot and algorithm version used.
- Human decisions and approval history.
- Offer, reservation, and commitment lifecycle.
- Production events and replanning history.
- Customer messages and notification timestamps.

## 8. What Stage 13 Does Not Do

Audit does not:

- Change the current production schedule.
- Change an accepted commitment.
- Recalculate a current estimate.
- Replace the authoritative ERP or Production records.

It preserves the facts, calculations, and decisions needed to explain the system's behaviour.

---

## 9. Stage 13 Summary

| Area | Decision |
| --- | --- |
| Main responsibility | Preserve and reproduce historical answers and decisions |
| Main component | Internal audit store |
| Inputs | Requests, snapshots, calculations, schedules, approvals, events, communications |
| Processing | Version, timestamp, link, preserve, and retrieve records |
| Output | Reproducible historical record |
| Scope | Cross-cutting; records are written throughout the workflow |

**Key principle:** Never rewrite what the system said in the past. Preserve the original answer and create a new version whenever conditions or calculations change.