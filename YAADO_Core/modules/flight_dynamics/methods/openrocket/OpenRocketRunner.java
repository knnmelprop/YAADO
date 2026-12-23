// SPDX-License-Identifier: Apache-2.0
// Runs one OpenRocket simulation for openrocket_flight.py (Java source launcher).
// Usage: java -cp OpenRocket.jar OpenRocketRunner.java input.txt model.ork
import info.openrocket.core.aerodynamics.BarrowmanCalculator;
import info.openrocket.core.aerodynamics.FlightConditions;
import info.openrocket.core.document.OpenRocketDocument;
import info.openrocket.core.document.OpenRocketDocumentFactory;
import info.openrocket.core.document.Simulation;
import info.openrocket.core.file.GeneralRocketSaver;
import info.openrocket.core.logging.WarningSet;
import info.openrocket.core.motor.Motor;
import info.openrocket.core.motor.MotorConfiguration;
import info.openrocket.core.motor.ThrustCurveMotor;
import info.openrocket.core.motor.Manufacturer;
import info.openrocket.core.rocketcomponent.AxialStage;
import info.openrocket.core.rocketcomponent.BodyTube;
import info.openrocket.core.rocketcomponent.FlightConfigurationId;
import info.openrocket.core.rocketcomponent.NoseCone;
import info.openrocket.core.rocketcomponent.Rocket;
import info.openrocket.core.rocketcomponent.Transition;
import info.openrocket.core.rocketcomponent.TrapezoidFinSet;
import info.openrocket.core.rocketcomponent.position.AxialMethod;
import info.openrocket.core.simulation.FlightData;
import info.openrocket.core.simulation.FlightDataBranch;
import info.openrocket.core.simulation.FlightDataType;
import info.openrocket.core.simulation.SimulationOptions;
import info.openrocket.core.startup.OpenRocketCore;
import info.openrocket.core.util.Coordinate;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

public class OpenRocketRunner {
    static final Map<String, String> in = new HashMap<>();
    static final List<String[]> fins = new ArrayList<>();

    static double num(String key) {
        return Double.parseDouble(in.get(key));
    }

    static double[] list(String key) {
        String[] parts = in.get(key).split(",");
        double[] out = new double[parts.length];
        for (int i = 0; i < parts.length; i++) out[i] = Double.parseDouble(parts[i]);
        return out;
    }

    static void emit(String key, Object value) {
        System.out.println("@@" + key + "=" + value);
    }

    public static void main(String[] args) throws Exception {
        for (String line : Files.readAllLines(Path.of(args[0]))) {
            String[] kv = line.split("=", 2);
            if (kv[0].equals("fin")) fins.add(kv[1].split(","));
            else in.put(kv[0], kv[1]);
        }
        OpenRocketCore.initialize();

        OpenRocketDocument document = OpenRocketDocumentFactory.createNewRocket();
        Rocket rocket = document.getRocket();
        AxialStage stage = (AxialStage) rocket.getChild(0);
        double radius = num("diameter") / 2;

        NoseCone nose = new NoseCone(
                Transition.Shape.valueOf(in.get("nose_shape")), num("nose_length"),
                num("nose_diameter") / 2);
        stage.addChild(nose);
        BodyTube body = new BodyTube(num("length") - num("nose_length"), radius, 0.002);
        stage.addChild(body);

        for (String[] f : fins) {
            // name, count, root, tip, sweep length, span, thickness, root LE from nose tip
            TrapezoidFinSet set = new TrapezoidFinSet();
            set.setName(f[0]);
            set.setFinCount(Integer.parseInt(f[1]));
            set.setRootChord(Double.parseDouble(f[2]));
            set.setTipChord(Double.parseDouble(f[3]));
            set.setSweep(Double.parseDouble(f[4]));
            set.setHeight(Double.parseDouble(f[5]));
            set.setThickness(Double.parseDouble(f[6]));
            body.addChild(set);
            set.setAxialMethod(AxialMethod.TOP);
            set.setAxialOffset(Double.parseDouble(f[7]) - num("nose_length"));
        }

        stage.setSubcomponentsOverriddenMass(true);
        stage.setMassOverridden(true);
        stage.setOverrideMass(num("structure_mass"));
        stage.setSubcomponentsOverriddenCG(true);
        stage.setCGOverridden(true);
        stage.setOverrideCGX(num("structure_cg"));

        double[] time = list("time");
        double[] thrust = list("thrust");
        double[] mass = list("motor_mass");
        Coordinate[] cg = new Coordinate[time.length];
        for (int i = 0; i < time.length; i++) {
            cg[i] = new Coordinate(num("motor_length") / 2, 0, 0, mass[i]);
        }
        ThrustCurveMotor motor = new ThrustCurveMotor.Builder()
                .setManufacturer(Manufacturer.getManufacturer("YAADO"))
                .setDesignation("YAADO")
                .setCommonName("YAADO")
                .setDigest("yaado")
                .setMotorType(Motor.Type.SINGLE)
                .setDiameter(num("motor_diameter"))
                .setLength(num("motor_length"))
                .setTimePoints(time)
                .setThrustPoints(thrust)
                .setCGPoints(cg)
                .setStandardDelays(new double[] {})
                .build();

        body.setMotorMount(true);
        body.setMotorOverhang(0);
        FlightConfigurationId id = new FlightConfigurationId();
        rocket.createFlightConfiguration(id);
        MotorConfiguration motorConfig = new MotorConfiguration(body, id);
        motorConfig.setMotor(motor);
        body.setMotorConfig(motorConfig, id);
        rocket.setSelectedConfiguration(id);
        rocket.enableEvents();

        Simulation simulation = new Simulation(document, rocket);
        simulation.setFlightConfigurationId(id);
        SimulationOptions options = simulation.getOptions();
        options.setLaunchRodLength(num("rail_length"));
        options.setLaunchRodAngle(Math.toRadians(num("rail_angle_from_vertical_deg")));
        options.setLaunchIntoWind(false);
        options.setLaunchRodDirection(Math.PI / 2);
        options.setLaunchAltitude(num("launch_altitude"));
        options.setWindSpeedAverage(num("wind_speed"));
        options.setWindSpeedDeviation(0);
        options.setWindDirection(Math.PI / 2);
        options.setISAAtmosphere(true);
        options.setRandomSeed(1);
        document.addSimulation(simulation);
        simulation.simulate();

        FlightData data = simulation.getSimulatedData();
        emit("apogee_altitude", data.getMaxAltitude());
        emit("max_velocity", data.getMaxVelocity());
        emit("max_mach", data.getMaxMachNumber());
        emit("time_to_apogee", data.getTimeToApogee());
        emit("rail_exit_velocity", data.getLaunchRodVelocity());

        FlightDataBranch branch = data.getBranch(0);
        List<Double> t = branch.get(FlightDataType.TYPE_TIME);
        List<Double> h = branch.get(FlightDataType.TYPE_ALTITUDE);
        List<Double> v = branch.get(FlightDataType.TYPE_VELOCITY_TOTAL);
        List<Double> m = branch.get(FlightDataType.TYPE_MACH_NUMBER);
        List<Double> total = branch.get(FlightDataType.TYPE_MASS);
        emit("liftoff_mass", total.get(0));
        for (int i = 0; i < t.size(); i++) {
            emit("sample", t.get(i) + "," + h.get(i) + "," + v.get(i) + "," + m.get(i));
            if (t.get(i) >= data.getTimeToApogee()) break;
        }

        FlightConditions conditions = new FlightConditions(rocket.getSelectedConfiguration());
        conditions.setMach(num("mach"));
        conditions.setAOA(0);
        Coordinate cp = new BarrowmanCalculator()
                .getCP(rocket.getSelectedConfiguration(), conditions, new WarningSet());
        emit("cp", cp.x);
        emit("cn_alpha", cp.weight);
        data.getWarningSet().forEach(w -> emit("warning", w.toString().replace('\n', ' ')));

        new GeneralRocketSaver().save(new File(args[1]), document);
        System.exit(0);
    }
}
