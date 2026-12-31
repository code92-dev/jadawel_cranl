/**
 * Made-up rows for the ready first screens, one set for each. Days are counted from
 * today, so a screen always has a day to show. Used by the tests, and as text in
 * the page that takes their pictures: it imports nothing.
 */
export function makeLookData(arabic) {
  const pad = (number) => String(number).padStart(2, '0')
  const day = (by) => {
    const date = new Date()
    date.setDate(date.getDate() + by)
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
  }
  const time = (hour) =>
    new Date(
      `${day(0)}T${pad(Math.floor(hour))}:${pad((hour % 1) * 60)}`
    ).toISOString()
  const ago = (minutes) => new Date(Date.now() - minutes * 60000).toISOString()
  const t = (ar, en) => (arabic ? ar : en)
  const rows = (names, list) =>
    list.map((cells) => ({
      values: Object.fromEntries(names.map((name, i) => [name, cells[i]])),
    }))
  // The board starts around the present hour, whenever this runs.
  const now = Math.min(15, Math.max(9, Math.floor(new Date().getHours())))
  // The first Sunday after today in a month that has two weeks left.
  const month = day(
    new Date().getDate() > 14 ? 31 - new Date().getDate() + 2 : 0
  )
  const inMonth = (date) => `${month.slice(0, 7)}-${pad(date)}`
  return {
    month: month.slice(0, 7),
    // A choice is the person's own word, so it is in their language too.
    names: {
      Butterflies: t('الفراشات', 'Butterflies'),
      Stars: t('النجوم', 'Stars'),
      Falcons: t('الصقور', 'Falcons'),
    },
    clinic: {
      doctors: rows(
        ['Name', 'Specialty'],
        [
          [t('د. ريم', 'Dr. Reem'), t('أسنان', 'Dentist')],
          [t('د. سامي', 'Dr. Sami'), t('جلدية', 'Skin')],
          [t('د. هالة', 'Dr. Hala'), t('أطفال', 'Children')],
        ]
      ),
      appointments: rows(
        ['Patient', 'Doctor', 'Start', 'Minutes', 'Status'],
        [
          [t('هند سالم', 'Hind Salem'), [1], time(now), '30', 'With doctor'],
          [
            t('ماجد الشهري', 'Majed Al Shehri'),
            [1],
            time(now + 1),
            '60',
            'Confirmed',
          ],
          [
            t('نوف المطيري', 'Nouf Al Mutairi'),
            [1],
            time(now + 2.5),
            '60',
            'Booked',
          ],
          [t('لطيفة ناصر', 'Latifa Nasser'), [2], time(now - 1), '30', 'Done'],
          [
            t('عبدالله فايز', 'Abdullah Fayez'),
            [2],
            time(now),
            '60',
            'Arrived',
          ],
          [
            t('أمل الدوسري', 'Amal Al Dosari'),
            [2],
            time(now + 2),
            '60',
            'Booked',
          ],
          [t('يوسف علي', 'Yousef Ali'), [3], time(now - 1), '30', 'Done'],
          [
            t('جود تركي', 'Joud Turki'),
            [3],
            time(now - 0.5),
            '60',
            'With doctor',
          ],
          [
            t('ريان بدر', 'Rayan Bader'),
            [3],
            time(now + 1.5),
            '60',
            'Confirmed',
          ],
        ]
      ),
    },
    restaurant: {
      orders: rows(
        ['Number', 'Placed', 'Status'],
        [
          [t('طاولة 5', 'Table 5'), ago(23), 'Open'],
          [t('طاولة 9', 'Table 9'), ago(14), 'Open'],
          [t('طاولة 3', 'Table 3'), ago(11), 'Open'],
          [t('طاولة 12', 'Table 12'), ago(6), 'Open'],
          [t('طاولة 7', 'Table 7'), ago(2), 'Open'],
          [t('طاولة 1', 'Table 1'), ago(16), 'Open'],
        ]
      ),
      order_items: rows(
        ['Dish', 'Order', 'Count', 'Done', 'Added'],
        [
          [t('برياني روبيان', 'Shrimp biryani'), [1], '2', false, day(0)],
          [t('كبسة لحم', 'Lamb kabsa'), [1], '1', false, day(0)],
          [t('كبسة لحم', 'Lamb kabsa'), [2], '2', false, day(0)],
          [t('سليق', 'Saleeg'), [2], '1', false, day(0)],
          [t('مشاوي', 'Mixed grill'), [3], '4', false, day(0)],
          [t('حمص', 'Hummus'), [3], '2', false, day(0)],
          [t('كبسة لحم', 'Lamb kabsa'), [4], '1', false, day(0)],
          [t('سليق', 'Saleeg'), [4], '1', false, day(0)],
          [t('كبسة لحم', 'Lamb kabsa'), [5], '2', false, day(0)],
          [t('حمص', 'Hummus'), [5], '1', false, day(0)],
          [t('كبسة دجاج', 'Chicken kabsa'), [6], '2', true, day(0)],
        ]
      ),
    },
    shop: {
      products: rows(
        ['Name', 'Left', 'Sold per day', 'On the way', 'Price'],
        [
          [t('تمر سكري', 'Sukkari dates'), '0', '3', '0', '31.00'],
          [t('قهوة عربية', 'Arabic coffee'), '8', '4', '0', '29.00'],
          [t('دلة رسلان', 'Coffee pot'), '5', '1', '0', '160.00'],
          [t('زعفران', 'Saffron'), '11', '1', '0', '70.00'],
          [t('عسل سدر', 'Sidr honey'), '34', '2', '0', '130.00'],
          [t('هيل', 'Cardamom'), '72', '3', '0', '17.00'],
        ]
      ),
    },
    building: {
      units: rows(
        ['Number', 'Floor'],
        [6, 5, 4, 3, 2, 1].flatMap((floor) =>
          [1, 2, 3, 4].map((unit) => [`${floor}0${unit}`, String(floor)])
        )
      ),
      technicians: rows(
        ['Name', 'Kind'],
        [
          [t('ياسر', 'Yasser'), 'Plumbing'],
          [t('ماهر', 'Maher'), 'Electricity'],
          [t('سعد', 'Saad'), 'Cooling'],
        ]
      ),
      requests: rows(
        ['Problem', 'Unit', 'Kind', 'Technician', 'Status', 'Opened'],
        [
          [
            t('المكيف لا يبرد', 'The air conditioner is warm'),
            [16],
            'Cooling',
            [],
            'New',
            day(0),
          ],
          [
            t('تسرب في سقف الحمام', 'A leak in the bathroom'),
            [1],
            'Plumbing',
            [],
            'New',
            day(0),
          ],
          [
            t('ضعف ضغط الماء', 'Low water pressure'),
            [17],
            'Plumbing',
            [],
            'New',
            day(-1),
          ],
          [
            t('سخان الماء لا يعمل', 'No hot water'),
            [7],
            'Plumbing',
            [1],
            'Working',
            day(-1),
          ],
          [
            t('لا كهرباء في المطبخ', 'No power in the kitchen'),
            [10],
            'Electricity',
            [2],
            'Working',
            day(-1),
          ],
        ]
      ),
    },
    invoices: {
      customers: rows(
        ['Name', 'Phone'],
        [
          [t('مطاعم السدرة', 'Al Sidra Restaurants'), ''],
          [t('شركة الأفق', 'Al Ofoq Company'), ''],
          [t('عيادات المدينة', 'City Clinics'), ''],
          [t('مؤسسة الرواد', 'Al Rowad'), ''],
          [t('وادي حنيفة', 'Wadi Hanifa'), ''],
          [t('دار النخيل', 'Dar Al Nakheel'), ''],
        ]
      ),
      invoices: rows(
        ['Number', 'Customer', 'Amount', 'Due', 'Status', 'Reminded'],
        [
          ['101', [1], '6400.00', day(-68), 'Sent', null],
          ['102', [2], '12400.00', day(-13), 'Sent', null],
          ['103', [3], '4750.00', day(-8), 'Sent', null],
          ['104', [4], '21300.00', day(3), 'Sent', null],
          ['105', [5], '8250.00', day(6), 'Sent', null],
          ['106', [6], '15900.00', day(12), 'Sent', null],
          ['107', [1], '9000.00', day(-90), 'Paid', null],
        ]
      ),
    },
    nursery: {
      children: rows(
        ['Name', 'Group'],
        [
          [
            'Butterflies',
            t('سارة لين عمر تالا فيصل جنى', 'Sara Leen Omar Tala Faisal Jana'),
          ],
          [
            'Stars',
            t(
              'يزيد لمار نايف دانة سلمان ملاك',
              'Yazeed Lamar Naif Dana Salman Malak'
            ),
          ],
          [
            'Falcons',
            t(
              'مشعل غلا زياد شهد باسل رند',
              'Mishal Ghala Ziad Shahad Basel Rand'
            ),
          ],
        ].flatMap(([group, names]) =>
          names.split(' ').map((name) => [name, group])
        )
      ),
      attendance: rows(
        ['Child', 'Day', 'State', 'With'],
        Array.from({ length: 18 }, (_, i) => i + 1)
          .filter((id) => ![4, 11, 15, 18].includes(id))
          .map((id) => [[id], day(0), 'In', null])
      ),
    },
    bookings: {
      places: rows(
        ['Name', 'Weekday price', 'Weekend price'],
        [
          [t('شاليه البحر', 'Sea chalet'), '550', '900'],
          [t('شاليه النخل', 'Palm chalet'), '500', '850'],
          [t('شاليه الرمل', 'Sand chalet'), '450', '750'],
        ]
      ),
      bookings: rows(
        ['Guest', 'Place', 'From', 'To', 'Status'],
        [
          [
            t('عائلة الشمري', 'Al Shammari family'),
            [1],
            inMonth(1),
            inMonth(2),
            'Booked',
          ],
          [t('أبو سلطان', 'Abu Sultan'), [1], inMonth(7), inMonth(9), 'Booked'],
          [t('منيرة', 'Munira'), [1], inMonth(12), inMonth(13), 'Booked'],
          [
            t('عائلة الحربي', 'Al Harbi family'),
            [1],
            inMonth(21),
            inMonth(24),
            'Booked',
          ],
          [t('نجلاء', 'Najla'), [2], inMonth(8), inMonth(8), 'Booked'],
        ]
      ),
    },
  }
}
/** The tables of a ready screen as the stand-in for the runtime takes them. */
export function makeLookTables(look, rows, names = {}) {
  let id = 0
  const named = (value) => names[value] || value
  return look.tables.map((table) => ({
    ...table,
    fields: table.fields.map((field) => ({
      id: ++id,
      ...field,
      options: field.options?.map((value) => ({
        id: ++id,
        value: named(value),
        color: 'gray',
      })),
    })),
    rows: rows[table.key].map((row) => ({
      values: Object.fromEntries(
        Object.entries(row.values).map(([name, value]) => [
          name,
          typeof value === 'string' ? named(value) : value,
        ])
      ),
    })),
  }))
}
