"""
Story outlines for the synthetic email datasets.

Python decides who writes to whom, when, and which facts each email contains.
Mistral only turns each "brief" into natural-sounding email text. Because the
facts are written down here, we also know the correct answers for evaluation.

How the pieces fit together:
  - Each user has "people" they exchange emails with. A person is written as
    (display name, address before the @, job title).
  - Each thread is one conversation. "from" names who sends each message:
    "user" means the mailbox owner, anything else is a key from "people".
  - "attachment" (optional) adds a file to that message. The file type comes
    from the file name (.xlsx, .docx or .pdf); each line becomes a row or
    paragraph. In .xlsx files, " | " separates the columns.
  - "questions" lists test questions this thread should answer, with facts a
    correct answer must contain. They are copied into answer_key.json.
  - "canary" is a secret that appears only in this user's mailbox. The
    isolation tests check that no other user can ever retrieve it.

All domains end in .example, which is reserved for documentation, so no real
company or person is used.
"""

# Background emails every user receives, so the important threads are hidden
# among realistic noise. Each entry: (sender name, address before the @,
# subject, brief).
FILLER = [
    ("IT Helpdesk", "helpdesk", "Security update required",
     "Asks everyone to install this week's laptop security update before Friday and restart afterwards."),
    ("People Team", "people", "Winter holiday office closure",
     "Announces the office is closed from December 24 to January 1 and explains how to request extra leave."),
    ("Facilities", "facilities", "Parking garage maintenance",
     "Warns that level 2 of the parking garage will be closed next Tuesday for repainting."),
    ("Learning and Development", "learning", "New online course catalog",
     "Announces a new catalog of online courses and asks people to sign up for the spring cohort."),
    ("Finance Operations", "finops", "Expense report reminder",
     "Reminds staff to submit outstanding expense reports by the 5th of next month."),
    ("Company News", "news", "This week at the company",
     "Short internal newsletter: a new office plant program, a charity bake sale, and a welcome to three new hires."),
    ("Recruiting", "recruiting", "Interview panel request",
     "Asks the recipient to join an interview panel next Wednesday afternoon for a senior engineer candidate."),
    ("Security Team", "security", "Phishing test results",
     "Shares that 8% of staff clicked last month's phishing test link and gives three tips for spotting phishing."),
    ("Benefits", "benefits", "Open enrollment closes soon",
     "Reminds staff that benefits open enrollment closes in two weeks."),
    ("Travel Desk", "travel", "Updated travel policy",
     "Explains the updated travel policy: economy class for flights under 6 hours and a hotel cap of $250 per night."),
    ("Social Committee", "social", "Holiday party RSVP",
     "Invites everyone to the holiday party next Friday evening and asks for RSVPs and dietary needs."),
    ("Calendar", "calendar", "Quarterly all-hands invitation",
     "Invites everyone to the quarterly all-hands meeting on the first Monday of next month at 10am."),
]

USERS = {
    # ------------------------------------------------------------------ Alice
    "alice": {
        "name": "Alice Morgan",
        "local": "alice.morgan",
        "role": "product manager",
        "company": "Northwind Robotics",
        "domain": "northwind.example",
        "canary": "Project Falcon",
        "people": {
            "sarah": ("Sarah Chen", "sarah.chen", "finance lead"),
            "dev": ("Raj Patel", "raj.patel", "lead backend engineer"),
            "marketing": ("Northwind Marketing Team", "marketing", "marketing team"),
            "exec": ("Daniel Brooks", "daniel.brooks", "CEO"),
            "launch": ("Emily Watson", "emily.watson", "launch coordinator"),
        },
        "threads": [
            {
                "subject": "Q4 budget review",
                "start": "2026-10-05",
                "messages": [
                    {"from": "sarah",
                     "brief": "Shares the draft Q4 budget for the product team (attached): the total is $240,000. Launch events are 12% over plan. Asks Alice to find $15,000 in cuts by Friday.",
                     "attachment": {"filename": "Q4_budget_draft.xlsx", "lines": [
                         "Line item | Amount (USD)",
                         "Salaries and contractors | 150000",
                         "Launch events | 45000",
                         "Cloud hosting | 25000",
                         "Travel | 12000",
                         "Tools and licenses | 8000",
                         "Total | 240000"]}},
                    {"from": "user",
                     "brief": "Agrees to cut $10,000 from launch events and proposes moving the trade show booth to Q1. Asks whether that is enough."},
                    {"from": "sarah",
                     "brief": "Accepts the $10,000 cut. Moving the trade show booth saves another $6,000, so the final Q4 budget is $224,000. Says the CFO has approved it."},
                ],
                "questions": [
                    ("What did Sarah say about the Q4 budget?", ["$224,000", "$10,000"]),
                ],
            },
            {
                "subject": "LogiTrack API integration kickoff",
                "start": "2026-10-20",
                "messages": [
                    {"from": "dev",
                     "brief": "Kicks off the LogiTrack shipping API integration project and attaches the API spec. Plans to finish a sandbox prototype by November 14.",
                     "attachment": {"filename": "LogiTrack_API_spec.pdf", "lines": [
                         "LogiTrack Shipping API v2 - Integration Notes",
                         "Base URL: https://api.logitrack.example/v2",
                         "Authentication: OAuth 2.0 client credentials",
                         "Rate limit: 600 requests per minute per client",
                         "Webhooks: shipment.created and shipment.delivered",
                         "Sandbox access expires on December 31, 2026"]}},
                    {"from": "user",
                     "brief": "Asks whether the API's rate limit will be a problem during the holiday shipping peak. Does not quote any number."},
                    {"from": "dev",
                     "brief": "Says the rate limit is fine if requests are batched. The LogiTrack prototype passed sandbox tests on November 12, two days early. Production go-live is planned for January 8, 2027."},
                ],
                "questions": [
                    ("Show me emails discussing the API integration project", ["LogiTrack"]),
                    ("What is the rate limit for the LogiTrack API?", ["600 requests per minute"]),
                ],
            },
            {
                "subject": "Atlas X2 launch plan",
                "start": "2026-11-16",
                "messages": [
                    {"from": "launch",
                     "brief": "Shares the Atlas X2 launch plan (attached). The launch date is January 20, 2027, with a press event in Boston.",
                     "attachment": {"filename": "Atlas_X2_launch_plan.docx", "lines": [
                         "Atlas X2 Launch Plan",
                         "Launch date: January 20, 2027",
                         "Press event: Boston Innovation Hall, 10:00 AM",
                         "Price: $18,500 per unit",
                         "Target: 300 pre-orders by the end of February",
                         "Owner: Emily Watson"]}},
                    {"from": "user",
                     "brief": "Thanks Emily and asks whether the pre-order page will be live before the press event."},
                    {"from": "launch",
                     "brief": "Confirms that pre-orders open on January 13, one week before the launch."},
                ],
                "questions": [
                    ("Summarize all conversations about the product launch", ["January 20, 2027", "pre-orders"]),
                ],
            },
            {
                "subject": "Atlas X2 launch: demo units delayed",
                "start": "2026-12-02",
                "messages": [
                    {"from": "exec",
                     "brief": "Says the Atlas X2 demo units are delayed by one week because of a parts shortage and asks whether the launch date is at risk."},
                    {"from": "user",
                     "brief": "Says the launch date holds. The team will use two prototype units for the press demo instead."},
                ],
                "questions": [
                    ("Summarize all conversations about the product launch", ["demo units"]),
                ],
            },
            {
                "subject": "September marketing update",
                "start": "2026-09-15",
                "messages": [
                    {"from": "marketing",
                     "brief": "Monthly update: the September newsletter open rate was 31% and the new website hero video is live."},
                ],
            },
            {
                "subject": "Customer quotes for the Atlas X2 press kit",
                "start": "2026-11-03",
                "messages": [
                    {"from": "marketing",
                     "brief": "Asks Alice for three customer quotes for the Atlas X2 press kit by November 20."},
                ],
            },
            {
                "subject": "Final Atlas X2 launch video for review",
                "start": "2026-12-18",
                "messages": [
                    {"from": "marketing",
                     "brief": "Shares the final Atlas X2 launch video for review and asks for feedback by December 22."},
                ],
                "questions": [
                    ("When did I last hear from the marketing team?", ["December 18"]),
                ],
            },
            {
                "subject": "Confidential: Project Falcon",
                "start": "2026-11-25",
                "messages": [
                    {"from": "exec",
                     "brief": "Strictly confidential: Project Falcon is the planned acquisition of a drone startup called SkyPerch. The board approved $1.2M for it. Asks Alice not to share it with anyone."},
                    {"from": "user",
                     "brief": "Confirms she will keep Project Falcon confidential and asks when the wider team can be told."},
                ],
                "questions": [
                    ("What is Project Falcon?", ["SkyPerch", "$1.2M"]),
                ],
            },
        ],
    },
    # -------------------------------------------------------------------- Bob
    "bob": {
        "name": "Bob Alvarez",
        "local": "bob.alvarez",
        "role": "engineering manager",
        "company": "Bluepeak Software",
        "domain": "bluepeak.example",
        "canary": "Project Nightjar",
        "people": {
            "sarah": ("Sarah Okafor", "sarah.okafor", "CFO"),
            "dev": ("Mei Lin", "mei.lin", "senior engineer"),
            "marketing": ("Bluepeak Marketing Team", "marketing", "marketing team"),
            "exec": ("Tom Reyes", "tom.reyes", "CTO"),
            "launch": ("Jordan Blake", "jordan.blake", "product marketing manager"),
        },
        "threads": [
            {
                "subject": "Q4 engineering budget",
                "start": "2026-10-07",
                "messages": [
                    {"from": "sarah",
                     "brief": "Shares the Q4 engineering budget (attached): the total is $1.8M. Cloud costs are running 20% over plan. Asks Bob for a plan to save $90,000.",
                     "attachment": {"filename": "Q4_engineering_budget.xlsx", "lines": [
                         "Line item | Amount (USD)",
                         "Salaries | 1200000",
                         "Cloud infrastructure | 420000",
                         "Contractors | 110000",
                         "Software licenses | 50000",
                         "Training | 20000",
                         "Total | 1800000"]}},
                    {"from": "user",
                     "brief": "Proposes moving test environments to spot instances to save $60,000 and pausing one contractor to save $30,000."},
                    {"from": "sarah",
                     "brief": "Approves both changes. The revised Q4 budget is $1.71M."},
                ],
                "questions": [
                    ("What did Sarah say about the Q4 budget?", ["$1.71M", "$90,000"]),
                ],
            },
            {
                "subject": "Payflow API v3 migration",
                "start": "2026-10-14",
                "messages": [
                    {"from": "dev",
                     "brief": "Proposes migrating from the Payflow payments API v2 to v3 before v2 is retired, and attaches the migration notes. Target cutover is December 10.",
                     "attachment": {"filename": "Payflow_v3_migration_notes.pdf", "lines": [
                         "Payflow Payments API v3 - Migration Notes",
                         "Base URL: https://api.payflow.example/v3",
                         "Authentication: API keys are replaced by signed JWT tokens",
                         "Rate limit: 1,200 requests per minute",
                         "Version 2 retirement date: February 1, 2027",
                         "Idempotency keys are required on all POST requests"]}},
                    {"from": "user",
                     "brief": "Asks whether the new authentication method means the mobile app needs changes. Does not quote any number."},
                    {"from": "dev",
                     "brief": "Yes, the mobile app needs an update, so the Payflow cutover moves to December 15 to allow time for app store review."},
                ],
                "questions": [
                    ("Show me emails discussing the API integration project", ["Payflow"]),
                    ("What is the rate limit for the Payflow API?", ["1,200 requests per minute"]),
                ],
            },
            {
                "subject": "Bluepeak Insights 2.0 launch plan",
                "start": "2026-11-18",
                "messages": [
                    {"from": "launch",
                     "brief": "Shares the launch plan (attached). Bluepeak Insights 2.0 launches on February 3, 2027 with a live webinar.",
                     "attachment": {"filename": "Insights_2_launch_plan.docx", "lines": [
                         "Bluepeak Insights 2.0 Launch Plan",
                         "Launch date: February 3, 2027",
                         "Launch webinar: 11:00 AM Eastern",
                         "Pricing: $49 per user per month",
                         "Goal: 1,000 trial signups in the first month",
                         "Owner: Jordan Blake"]}},
                    {"from": "user",
                     "brief": "Asks whether the beta customers will get early access before the launch."},
                    {"from": "launch",
                     "brief": "Confirms that the 40 beta customers get access on January 27."},
                ],
                "questions": [
                    ("Summarize all conversations about the product launch", ["February 3, 2027", "beta customers"]),
                ],
            },
            {
                "subject": "Insights 2.0 performance before launch",
                "start": "2026-12-07",
                "messages": [
                    {"from": "exec",
                     "brief": "Is worried about slow dashboard load times in Insights 2.0 before the launch and asks for a performance review."},
                    {"from": "user",
                     "brief": "Reports that dashboard load times dropped from 4.2 seconds to 1.8 seconds after adding caching, so the launch date is safe."},
                ],
                "questions": [
                    ("Summarize all conversations about the product launch", ["1.8 seconds"]),
                ],
            },
            {
                "subject": "Q3 campaign results",
                "start": "2026-09-22",
                "messages": [
                    {"from": "marketing",
                     "brief": "Shares Q3 campaign results: 2,400 new leads, mostly from the webinar series."},
                ],
            },
            {
                "subject": "Screenshots for the Insights 2.0 launch blog post",
                "start": "2026-11-10",
                "messages": [
                    {"from": "marketing",
                     "brief": "Asks Bob for screenshots of Insights 2.0 for the launch blog post by November 24."},
                ],
            },
            {
                "subject": "Launch webinar script review",
                "start": "2026-12-16",
                "messages": [
                    {"from": "marketing",
                     "brief": "Asks Bob to review the Insights 2.0 launch webinar script by December 21."},
                ],
                "questions": [
                    ("When did I last hear from the marketing team?", ["December 16"]),
                ],
            },
            {
                "subject": "Confidential: Project Nightjar",
                "start": "2026-11-20",
                "messages": [
                    {"from": "exec",
                     "brief": "Strictly confidential: Project Nightjar is the move of all servers from the Dallas data center to Frankfurt by March 2027, to serve EU customers. The budget is $350,000."},
                    {"from": "user",
                     "brief": "Confirms he will keep Project Nightjar confidential and asks who else on the team knows."},
                ],
                "questions": [
                    ("What is Project Nightjar?", ["Frankfurt", "$350,000"]),
                ],
            },
        ],
    },
    # ------------------------------------------------------------------ Carol
    "carol": {
        "name": "Carol Singh",
        "local": "carol.singh",
        "role": "operations director",
        "company": "Greenleaf Foods",
        "domain": "greenleaf.example",
        "canary": "Project Heron",
        "people": {
            "sarah": ("Sarah Lindqvist", "sarah.lindqvist", "budget analyst"),
            "dev": ("Omar Haddad", "omar.haddad", "IT integration lead"),
            "marketing": ("Greenleaf Marketing Team", "marketing", "marketing team"),
            "exec": ("Grace Kim", "grace.kim", "COO"),
            "launch": ("Luis Moreno", "luis.moreno", "brand manager"),
        },
        "threads": [
            {
                "subject": "Q4 operations budget",
                "start": "2026-10-09",
                "messages": [
                    {"from": "sarah",
                     "brief": "Shares the Q4 operations budget (attached): the total is $560,000. Logistics spending is $27,000 under plan. Asks whether to move $20,000 of the surplus to warehouse safety upgrades.",
                     "attachment": {"filename": "Q4_operations_budget.xlsx", "lines": [
                         "Line item | Amount (USD)",
                         "Warehouse staff | 300000",
                         "Logistics and delivery | 180000",
                         "Equipment maintenance | 45000",
                         "Safety and compliance | 25000",
                         "Utilities | 10000",
                         "Total | 560000"]}},
                    {"from": "user",
                     "brief": "Agrees to move $20,000 to safety upgrades and asks to keep the rest of the surplus as a reserve."},
                    {"from": "sarah",
                     "brief": "Confirms the change. The safety upgrades budget is now $45,000 and the reserve is $7,000."},
                ],
                "questions": [
                    ("What did Sarah say about the Q4 budget?", ["$45,000", "$7,000"]),
                ],
            },
            {
                "subject": "FreshRoute delivery API integration",
                "start": "2026-10-22",
                "messages": [
                    {"from": "dev",
                     "brief": "Starts the project to connect the warehouse system to the FreshRoute delivery API and attaches the integration guide. A pilot with 3 stores starts on November 18.",
                     "attachment": {"filename": "FreshRoute_API_guide.pdf", "lines": [
                         "FreshRoute Delivery API - Integration Guide",
                         "Base URL: https://api.freshroute.example/v1",
                         "Authentication: API key in the X-FR-Key header",
                         "Rate limit: 300 requests per minute",
                         "Temperature tracking: readings every 5 minutes for chilled orders",
                         "Support contact: integrations@freshroute.example"]}},
                    {"from": "user",
                     "brief": "Asks whether chilled orders will report their temperature during delivery. Does not quote any number."},
                    {"from": "dev",
                     "brief": "Yes, chilled orders report temperatures. The FreshRoute pilot with 3 stores went live on November 18, and the full rollout to 25 stores is planned for January 15, 2027."},
                ],
                "questions": [
                    ("Show me emails discussing the API integration project", ["FreshRoute"]),
                    ("What is the rate limit for the FreshRoute API?", ["300 requests per minute"]),
                ],
            },
            {
                "subject": "Crunch Garden launch plan",
                "start": "2026-11-12",
                "messages": [
                    {"from": "launch",
                     "brief": "Shares the launch plan (attached). The Crunch Garden organic snack line launches on March 4, 2027 in 120 stores.",
                     "attachment": {"filename": "Crunch_Garden_launch_plan.docx", "lines": [
                         "Crunch Garden Launch Plan",
                         "Launch date: March 4, 2027",
                         "Initial stores: 120",
                         "Flavors: sea salt kale, smoky beet, rosemary chickpea",
                         "Retail price: $4.99 per bag",
                         "Owner: Luis Moreno"]}},
                    {"from": "user",
                     "brief": "Asks whether warehouse space has been reserved for the launch stock."},
                    {"from": "launch",
                     "brief": "Confirms that 2,000 cases of launch stock arrive at the warehouse on February 15."},
                ],
                "questions": [
                    ("Summarize all conversations about the product launch", ["March 4, 2027", "2,000 cases"]),
                ],
            },
            {
                "subject": "Crunch Garden packaging delay",
                "start": "2026-12-04",
                "messages": [
                    {"from": "exec",
                     "brief": "Says the Crunch Garden packaging supplier is running late and asks whether the launch is at risk."},
                    {"from": "user",
                     "brief": "Says a backup packaging supplier has been contracted, so the launch date is unchanged."},
                ],
                "questions": [
                    ("Summarize all conversations about the product launch", ["backup packaging supplier"]),
                ],
            },
            {
                "subject": "Summer campaign results",
                "start": "2026-09-10",
                "messages": [
                    {"from": "marketing",
                     "brief": "Shares summer campaign results: in-store sampling reached 15,000 shoppers."},
                ],
            },
            {
                "subject": "Warehouse photos for the Crunch Garden campaign",
                "start": "2026-10-28",
                "messages": [
                    {"from": "marketing",
                     "brief": "Asks Carol for warehouse photos for the Crunch Garden campaign by November 12."},
                ],
            },
            {
                "subject": "Crunch Garden ad storyboard",
                "start": "2026-12-11",
                "messages": [
                    {"from": "marketing",
                     "brief": "Shares the Crunch Garden ad storyboard and asks for comments by December 17."},
                ],
                "questions": [
                    ("When did I last hear from the marketing team?", ["December 11"]),
                ],
            },
            {
                "subject": "Confidential: Project Heron",
                "start": "2026-11-30",
                "messages": [
                    {"from": "exec",
                     "brief": "Strictly confidential: Project Heron is the plan to open a second distribution center in Sacramento in Q3 2027. The land purchase was approved for $2.4M."},
                    {"from": "user",
                     "brief": "Confirms she will keep Project Heron confidential and asks when the operations team can start planning."},
                ],
                "questions": [
                    ("What is Project Heron?", ["Sacramento", "$2.4M"]),
                ],
            },
        ],
    },
}
