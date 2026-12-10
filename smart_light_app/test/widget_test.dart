import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:smart_light_app/main.dart';

void main() {
  testWidgets('Starts in safe demo mode and switches LED on/off', (
    tester,
  ) async {
    tester.view.devicePixelRatio = 1.0;
    tester.view.physicalSize = const Size(430, 932);

    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    await tester.pumpWidget(const SmartLightApp());
    await tester.pumpAndSettle();

    // Check initial state
    expect(find.text('Light is OFF'), findsOneWidget);

    // Test ON
    final onButton = find.text('TURN ON');

    await tester.ensureVisible(onButton);
    await tester.pumpAndSettle();

    expect(onButton.hitTestable(), findsOneWidget);

    await tester.tap(onButton);
    await tester.pumpAndSettle();

    expect(find.text('Light is ON'), findsOneWidget);

    // Test OFF
    final offButton = find.text('TURN OFF');

    await tester.ensureVisible(offButton);
    await tester.pumpAndSettle();

    expect(offButton.hitTestable(), findsOneWidget);

    await tester.tap(offButton);
    await tester.pumpAndSettle();

    expect(find.text('Light is OFF'), findsOneWidget);
  });
}
